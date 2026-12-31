"""Small, dependency-free statistical models for synchronized sensor groups."""
from math import atan2, cos, sin, sqrt
from statistics import fmean, pstdev


def dot(a, b):
    return sum(x*y for x, y in zip(a, b, strict=True))


def eigen(matrix):
    """Symmetric Jacobi rotations, descending eigenvalues and row eigenvectors."""
    a = [list(row) for row in matrix]
    n = len(a)
    v = [[float(i == j) for j in range(n)] for i in range(n)]
    for _ in range(50*n*n):
        p, q = max(((i,j) for i in range(n) for j in range(i)), key=lambda ij: abs(a[ij[0]][ij[1]]))
        if abs(a[p][q]) < 1e-10:
            return sorted(((a[i][i], v[i]) for i in range(n)), reverse=True)
        angle = atan2(2*a[p][q], a[p][p]-a[q][q])/2
        c, s = cos(angle), sin(angle)
        for m in (a, v):
            for i in range(n):
                x, y = m[p][i], m[q][i]
                m[p][i], m[q][i] = c*x+s*y, c*y-s*x
        for row in a:
            x, y = row[p], row[q]
            row[p], row[q] = c*x+s*y, c*y-s*x
    raise ArithmeticError('Covariance decomposition did not converge')


def ranks(values):
    ordered = sorted(values)
    return [(ordered.index(x)+len(values)-1-ordered[::-1].index(x))/2 for x in values]


def corr(x, y):
    a, b = fmean(x), fmean(y)
    scale = pstdev(x)*pstdev(y)
    return None if not scale else fmean((u-a)*(w-b) for u,w in zip(x,y))/scale


def standardize(model, row):
    return [(x-m)/s for x,m,s in zip(row, model['mean'], model['scale'], strict=True)]


def scores(model, z):
    projections = [(max(0, val), vec, dot(vec,z)) for val,vec in model['basis']]
    keep = projections[:model['k']]
    reconstructed = [sum(t*v[i] for _,v,t in keep) for i in range(len(z))]
    # Linear MSET: D(D' D + lambda I)^-1 D' z in the covariance eigenbasis.
    estimate = [sum(t*v[i]*l/(l+.1) for l,v,t in projections) for i in range(len(z))]
    residual = [(a-b)**2 for a,b in zip(z,reconstructed)]
    return dict(t2=sum(t*t/max(l,.01) for l,_,t in keep), spe=sum(residual),
                mahalanobis2=sum(t*t/(l+.1) for l,_,t in projections),
                mset=sum((x-y)**2 for x,y in zip(z,estimate))), residual


def fit(rows):
    cols = list(zip(*rows, strict=True))
    mu = list(map(fmean,cols))
    model = dict(mean=mu, scale=[max(pstdev(c),.01*abs(m),1e-9) for c,m in zip(cols,mu)])
    normalized = [standardize(model,row) for row in rows]
    channels = list(zip(*normalized))
    basis = eigen([[dot(a,b)/len(rows) for b in channels] for a in channels])
    total = sum(l for l,_ in basis)
    k, captured = 0, 0
    for val,_ in basis:
        k += 1
        captured += val
        if captured >= .9*total:
            break
    model.update(basis=basis,k=k)
    training = [scores(model,z)[0] for z in normalized]
    floors = dict(t2=9, spe=4, mahalanobis2=12, mset=1)
    model['limits'] = {key:max(floor,1.25*max(r[key] for r in training)) for key,floor in floors.items()}
    model['pairs'] = []
    for i,a in enumerate(cols):
        for j,b in enumerate(cols[:i]):
            model['pairs'].append(dict(i=i,j=j,pearson=corr(a,b),spearman=corr(ranks(a),ranks(b)),
                                       i_leads=corr(a[:-1],b[1:]),j_leads=corr(b[:-1],a[1:])))
    return model


def assess(model, row, previous):
    z = standardize(model,row)
    raw, residual = scores(model,z)
    ratios = {key:v/model['limits'][key] for key,v in raw.items()}
    broken = []
    for pair in model['pairs']:
        i,j = pair['i'],pair['j']
        for kind,x,y in [('pearson',z[i],z[j]),
                         ('i_leads',previous[i] if previous else None,z[j]),
                         ('j_leads',previous[j] if previous else None,z[i])]:
            r = pair[kind]
            if x is not None and r is not None and abs(r) >= .8 and abs(y-r*x) > 4*sqrt(max(.1,1-r*r)):
                broken.append([i,j,kind])
    return dict(scores=raw, ratios=ratios, broken=broken, residual=residual,
                anomaly=sum(v>=1 for v in ratios.values())>=2 or bool(broken)), z

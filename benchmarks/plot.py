"""Render diagnostic curves without introducing runtime dependencies."""


def plot(points, path):
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 860 380">',
             '<rect width="100%" height="100%" fill="white"/>',
             '<g font-family="sans-serif" fill="#18374b" text-anchor="middle">']
    for left, title, xname, yname, xi, yi in (
            (70,'ROC','False positive rate','Recall',1,2),
            (500,'Precision and recall','Recall','Precision',2,3)):
        parts.append(f'<text x="{left+150}" y="23" font-weight="bold">{title}</text>')
        for i in range(5):
            x, y = left + i*75, 310-i*65
            parts.extend([f'<path d="M{x} 50v260 M{left} {y}h300" stroke="#dae2e8"/>',
                          f'<text x="{x}" y="332">{i/4:g}</text>',
                          f'<text x="{left-23}" y="{y+5}">{i/4:g}</text>'])
        parts.extend([f'<text x="{left+150}" y="362">{xname}</text>',
                      f'<text transform="translate({left-52},180) rotate(-90)">{yname}</text>'])
        if xi == 1:
            parts.append(f'<path d="M{left} 310l300 -260" stroke="#789" stroke-dasharray="4 4"/>')
        coords = [f'{left+300*p[xi]:.2f},{310-260*p[yi]:.2f}' for p in points]
        parts.append('<polyline fill="none" stroke="#00796b" stroke-width="2" points="' +
                     ' '.join(coords) + '"/>')
    path.write_text('\n'.join(parts)+'</g></svg>')

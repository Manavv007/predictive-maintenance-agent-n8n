const $ = selector => document.querySelector(selector);
const num = n => n == null ? '—' : Number(n.toFixed(2)).toString();
const clock = ts => new Date(ts).toLocaleTimeString([], {hour:'2-digit', minute:'2-digit'});
const id = s => s.machine + ' / ' + s.sensor;
const escapeText = s => String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
let key = '', state, selected, busy = false;

async function request(path, body) {
  const response = await fetch(path, {
    headers: {'Content-Type':'application/json', 'X-API-Key':key},
    method: body ? 'POST' : 'GET', body: JSON.stringify(body)
  });
  if (response.status === 401) {
    $('form').hidden = false;
    $('#panel').hidden = true;
    key = '';
  }
  const result = await response.json();
  if (!response.ok) throw Error(result.error);
  return result;
}

function chart(stream) {
  const points = stream.points, last = points.at(-1);
  $('#detail').innerHTML = `<b>${num(last.metric)} ${last.unit}</b>
    <em class="${last.severity || last.reason}">${last.reason.replace('_',' ')}</em>
    <small>Baseline ${num(last.baseline)} · z ${num(last.z)}</small>`;
  const values = points.flatMap(p => [p.metric,p.baseline]).filter(v => v != null);
  const pad = (Math.max(...values)-Math.min(...values)) * .12 || 1;
  const low = Math.min(...values)-pad, high = Math.max(...values)+pad;
  const x = i => 64 + 588*i/Math.max(1, points.length-1);
  const y = v => 191-171*(v-low)/(high-low);
  const line = field => points.map((p,i) => p[field] == null ? '' : x(i)+','+y(p[field])).join(' ');
  const svg = $('#chart');
  svg.setAttribute('aria-label', id(stream)+' last '+points.length+' readings in '+last.unit);
  svg.innerHTML = Array.from({length:5}, (_,i) => {
    const v = low+(high-low)*i/4;
    return `<path d="M64 ${y(v)}H652" stroke="#e5ebee"/><text x="54" y="${y(v)+4}" text-anchor="end" fill="currentColor">${num(v)}</text>`;
  }).join('') + `
    <polygon points="64,191 ${line('metric')} ${x(points.length-1)},191" fill="#ecf8f6"/>
    <polyline points="${line('baseline')}" fill="none" stroke="#8795ac" stroke-width="2" stroke-dasharray="5 5"/>
    <polyline points="${line('metric')}" fill="none" stroke="#00867b" stroke-width="2.5"/>
    ${points.map((p,i) => `<circle cx="${x(i)}" cy="${y(p.metric)}" r="${p.severity ? 5 : 3}" fill="${p.severity ? '#df4545' : '#00867b'}"><title>${escapeText(new Date(p.ts).toLocaleString())} · ${p.metric} ${p.unit}</title></circle>`).join('')}
    <text x="64" y="217" fill="currentColor">${clock(points[0].ts)}</text>
    <text x="652" y="217" fill="currentColor" text-anchor="end">${clock(last.ts)}</text>`;
}

function render() {
  const {streams, tickets, pending} = state;
  const active = tickets.filter(t => t.status !== 'resolved');
  const stats = {'Machines':new Set(streams.map(s=>s.machine)).size, 'Active tickets':active.length,
    'Critical tickets':active.filter(t=>t.severity==='critical').length, 'Alerts queued':pending};
  $('#stats').innerHTML = Object.entries(stats).map(([k,v])=>`<article><small>${k}</small><b>${v}</b></article>`).join('');
  const level = s => ['critical','high','medium'].indexOf(s.points.at(-1).severity) + 1 || 4;
  streams.sort((a,b)=>level(a)-level(b) || id(a).localeCompare(id(b)));
  const current = streams.find(s=>id(s)===selected) || streams[0];
  $('select').replaceChildren(...streams.map(s=>new Option(id(s),id(s))));
  if (current) {
    selected = $('select').value = id(current);
    chart(current);
  } else {
    $('#detail').textContent = 'Send a reading to start monitoring.';
    $('#chart').replaceChildren();
  }
  const filter = $('[type=search]').value.toLowerCase();
  $('#streams').innerHTML = streams.filter(s=>id(s).toLowerCase().includes(filter)).map(s=>{
    const p = s.points.at(-1);
    return `<button data-stream="${id(s)}" aria-pressed="${selected===id(s)}"><b>${s.machine}<small>${s.sensor} · ${num(p.metric)} ${p.unit}</small></b>
      <em class="${p.severity || p.reason}">${p.severity || p.reason.replace('_',' ')}</em></button>`;
  }).join('') || 'No matching streams';
  $('#tickets').innerHTML = ($('[type=checkbox]').checked ? tickets : active).map(t=>`
    <div class="ticket">
    <button data-stream="${id(t)}" ${streams.some(s=>id(s)===id(t))?'':'disabled'}>#${t.id} · ${t.machine}<small>${t.sensor} · ${t.hits} hit${t.hits===1?'':'s'}</small></button>
    <div><em class="${t.severity}">${t.severity}</em></div>
    <div>${num(t.metric)} ${t.unit} · z ${num(t.z)}<small>Baseline ${num(t.baseline)}</small></div>
    <div>${t.status}<small>${clock(t.last_seen)}</small></div>
    <div class="actions">${t.status==='open'?`<button data-ticket="${t.id}" data-status="acknowledged">Acknowledge</button>`:''}
    ${t.status!=='resolved'?`<button data-ticket="${t.id}" data-status="resolved">Resolve</button>`:''}</div></div>`).join('') || 'No active tickets';
}

async function refresh(action) {
  if (busy) return;
  busy = true;
  try {
    if (action) await request('/v1/tickets/'+action.ticket,{status:action.status});
    state = await request('/v1/overview');
    $('form').hidden = $('[role=alert]').hidden = true;
    $('#panel').hidden = false;
    showBaselines(state.baselines);
    showGroups(state.groups);
    const streams = state.quality || [];
    $('#quality').hidden = !streams.length;
    $('#quality-list').replaceChildren(...streams.map(s => {
      const row = document.createElement('p');
      const status = s.issues.join(', ').replaceAll('_', ' ') || (s.total ? 'clear' : 'waiting');
      row.textContent = id(s)+' · '+status+' · '+(s.score == null ? '—' : s.score+'% accepted')+
        ' · '+s.rejected+' quarantined of '+s.total;
      return row;
    }));
    $('#updated').textContent = 'Updated '+new Date().toLocaleTimeString();
    render();
  } catch (error) {
    $('[role=alert]').hidden = false;
    $('[role=alert]').textContent = error.message;
  } finally { busy = false; }
}
$('form').onsubmit = event => {
  event.preventDefault();
  key = $('[type=password]').value;
  $('form').reset();
  refresh();
};
$('select').onchange = e => { selected=e.target.value; render(); };
$('[type=search]').oninput = $('[type=checkbox]').onchange = render;
$('#panel').onclick = e => {
  const data = e.target.closest('button')?.dataset;
  if (data?.stream) { selected=data.stream; render(); }
  if (data?.ticket) refresh(data);
};
request('/health').then(info=>{
  $('#mode').textContent = info.demo ? 'Demo · simulated data' : 'Operator console';
  if (info.demo) refresh();
  else $('form').hidden = false;
}).catch(()=> $('#mode').textContent='Service unavailable');
setInterval(()=>{ if (!$('#panel').hidden && !document.hidden && document.activeElement === document.body) refresh(); },10000);


function showBaselines({streams, history}) {
  $('#baselines').hidden = !streams.length;
  const label = s => [s.machine_id, s.sensor, s.operating_state].join(' / ');
  $('#baseline-list').replaceChildren(...streams.map(s => {
    const row = document.createElement('p');
    const status = s.reference == null ? 'Learning '+s.count+'/100' :
      s.review_required ? 'Review sustained shift' : s.alarm ? 'Shift' :
      s.verified ? 'Verified reference' : 'Provisional reference';
    row.textContent = label(s)+' · v'+s.version+' · '+status+' · reference '+num(s.reference)+
      ' · current baseline '+num(s.center)+' · drift '+num(s.drift_z)+' σ ';
    if (s.reference != null) {
      for (const action of ['verify','reset']) {
        const button = document.createElement('button');
        button.textContent = action === 'verify' ? 'Verify' : 'Reset';
        button.onclick = async () => {
          const reason = prompt('Reason to '+action+' '+label(s)+'?');
          if (!reason || !confirm('Confirm equipment is healthy and '+action+' this reference?')) return;
          try {
            await request('/v1/baselines', {...s, action, reason, confirmed_healthy:true});
            await refresh();
          } catch (error) {
            alert(error.message);
          }
        };
        row.append(' ', button);
      }
    }
    return row;
  }));
  $('#baseline-history').replaceChildren(...history.map(h => {
    const line = document.createElement('p');
    line.textContent = new Date(h.at).toLocaleString()+' · '+label(h.before)+' · '+h.action+
      ' v'+h.before.version+' → v'+h.version+' · previous reference '+num(h.before.reference)+' · '+h.reason;
    return line;
  }));
}


function showGroups(groups) {
  $('#groups').hidden = groups.length === 0;
  const list = $('#group-list');
  list.replaceChildren();
  for (const group of groups) {
    const title = document.createElement('h3');
    title.textContent = group.machine_id+' · '+group.profile+' · v'+group.version;
    list.append(title);
    for (const s of group.states || []) {
      const line = document.createElement('p');
      let status = 'Learning · '+s.remaining+' samples remaining';
      if (s.status === 'incomplete') status = 'Unavailable · '+s.unavailable.join(', ');
      if (s.status === 'scored') {
        status = s.persistent ? 'Persistent deviation' : s.anomaly ? 'Deviation' : 'Within limits';
        const top = Object.entries(s.residual).sort((a,b) => b[1]-a[1])[0];
        status += ' · '+Object.entries(s.ratios).map(([k,v]) => k+' '+num(v)+'×').join(' · ');
        if (top[1] > 0.001) status += ' · Largest PCA residual '+top[0];
        if (s.broken.length) status += ' · Check '+s.broken.slice(0,3).map(p => p.join(' / ')).join(', ');
      }
      line.textContent = s.operating_state+' · '+clock(s.ts)+' · '+status;
      list.append(line);
    }
    if (!group.states) list.append('Waiting for synchronized measurements');
  }
}

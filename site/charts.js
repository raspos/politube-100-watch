const NS='http://www.w3.org/2000/svg';
const colors={total:'#252b33',progressive:'#245bb5',conservative:'#b94747',unclassified:'#858d97'};
export const finite=v=>typeof v==='number'&&Number.isFinite(v);
export function num(v,d=0){return finite(v)?v.toLocaleString('ko-KR',{maximumFractionDigits:d}):'N/A'}
export function compact(v){if(!finite(v))return 'N/A';if(Math.abs(v)>=1e8)return num(v/1e8,1)+'억';if(Math.abs(v)>=1e4)return num(v/1e4,1)+'만';return num(v,1)}
function el(name,attrs={},text){const n=document.createElementNS(NS,name);for(const [k,v] of Object.entries(attrs))n.setAttribute(k,String(v));if(text!==undefined)n.textContent=text;return n}
const stamp=d=>Date.parse(d+'T00:00:00+09:00');
const monthNumber=date=>Number(date.slice(0,4))*12+Number(date.slice(5,7));
export function monthlyViews(series, keys) {
  const months = new Map();
  for (const row of series) {
    const month = row.date.slice(0, 7);
    if (!months.has(month)) months.set(month, new Map());
    months.get(month).set(row.date, row);
  }
  return [...months.entries()].sort(([a], [b]) => a.localeCompare(b)).map(([month, rows]) => {
    const [year, number] = month.split('-').map(Number);
    const days = new Date(Date.UTC(year, number, 0)).getUTCDate();
    const result = {date:month + '-' + days};
    for (const key of keys) {
      const values = Array.from({length:days}, (_, index) => rows.get(
        month + '-' + String(index + 1).padStart(2, '0')
      )?.[key]);
      result[key] = values.every(finite) ? values.reduce((sum, value) => sum + value, 0) : null;
    }
    return result;
  });
}
export function drawChart(container,series,keys,events,{start,end,unit='명',eventLines=true,labels={total:'전체'},empty='수집된 시계열 없음',monthly=false}={}){
  container.replaceChildren();
  const w=Math.max(container.clientWidth,280),h=container.clientHeight||240,left=52,right=16,top=20,bottom=30;
  const svg=el('svg',{viewBox:`0 0 ${w} ${h}`,role:'img','aria-label':`${Object.values(labels).join(', ')} 시계열. 단위 ${unit}. ${start}부터 ${end}까지.`});
  const t0=stamp(start),t1=Math.max(stamp(end),t0+86400000),x=d=>left+(stamp(d)-t0)/(t1-t0)*(w-left-right);
  const rows=series.filter(r=>r.date>=start&&r.date<=end);
  const values=rows.flatMap(r=>keys.map(k=>r[k]).filter(finite));
  const max=values.length?Math.max(...values,1)*1.08:1;
  const y=v=>h-bottom-v/max*(h-top-bottom);
  for(let i=0;i<4;i++){const v=max*i/3,yy=y(v);svg.append(el('line',{x1:left,y1:yy,x2:w-right,y2:yy,stroke:'#e8ecf0','stroke-width':1}));if(values.length)svg.append(el('text',{x:left-8,y:yy+4,'text-anchor':'end'},compact(v)))}
  svg.append(el('text',{x:left,y:12},unit));
  for(let i=0;i<4;i++){const d=new Date(t0+(t1-t0)*i/3);const date=new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Seoul',year:'numeric',month:'2-digit',day:'2-digit'}).format(d);svg.append(el('text',{x:left+(w-left-right)*i/3,y:h-7,'text-anchor':i===0?'start':i===3?'end':'middle'},monthly||(t1-t0)>366*86400000?date.slice(0,7):date.slice(5)))}
  if(eventLines)events.filter(e=>e.date>=start&&e.date<=end).forEach((e,i)=>{const xx=x(e.date);svg.append(el('line',{x1:xx,y1:top,y2:h-bottom,x2:xx,stroke:'#929aa5','stroke-width':1,'stroke-dasharray':'3 4'}));const tx=el('text',{x:Math.min(Math.max(xx+4,left),w-100),y:top+12+(i%2)*14},e.label);svg.append(tx);const title=el('title',{},e.date+' '+e.label);tx.append(title)});
  for(const key of keys){let prev=null,points=[];const flush=()=>{if(points.length>1)svg.append(el('polyline',{points:points.map(p=>`${p.x},${p.y}`).join(' '),fill:'none',stroke:colors[key]||colors.total,'stroke-width':1.8,'stroke-linejoin':'round'}));points=[]};for(const r of rows){if(!finite(r[key])){flush();prev=null;continue}if(prev&&(monthly?monthNumber(r.date)-monthNumber(prev)>1:stamp(r.date)-stamp(prev)>86400000*1.5))flush();const p={x:x(r.date),y:y(r[key])};points.push(p);const dot=el('circle',{cx:p.x,cy:p.y,r:rows.length>100?1:2,fill:colors[key]||colors.total});dot.append(el('title',{},`${monthly?r.date.slice(0,7):r.date} · ${labels[key]||key}: ${num(r[key],2)} ${unit}`));svg.append(dot);prev=r.date}flush()}
  container.append(svg);
  if(!values.length){const message=document.createElement('div');message.className='chart-empty';const strong=document.createElement('strong');strong.textContent='N/A';const sub=document.createElement('span');sub.textContent=empty;message.append(strong,sub);container.append(message)}
}
export function spark(values, label = '관측 구독자 추이') {
  const valid = values.filter(finite);
  if (valid.length < 2) return 'N/A';
  const min = Math.min(...valid), span = Math.max(...valid) - min || 1;
  const points = values.map((value, index) => finite(value) ? [
    (index / (values.length - 1) * 82 + 1).toFixed(1),
    (21 - (value - min) / span * 18).toFixed(1),
  ] : null);
  // Set the label via the DOM so an attribute never contains unescaped text.
  const graph = el('svg', {class:'spark', viewBox:'0 0 85 23', role:'img', 'aria-label':label});
  const path = points.map((point, index) => point ? (points[index - 1] ? 'L' : 'M') + point.join(',') : '').join('');
  graph.append(el('path', {d:path, fill:'none', stroke:'currentColor', 'stroke-width':1.4}));
  for (const [index, point] of points.entries()) {
    if (point && !points[index - 1] && !points[index + 1]) {
      graph.append(el('circle', {cx:point[0], cy:point[1], r:1.5, fill:'currentColor'}));
    }
  }
  return graph.outerHTML;
}

(() => {
 const get = id => document.getElementById(id);
 const report = JSON.parse(get('hourly-data').textContent);
 const cpc = get('comparison-cpc'), lpar = get('comparison-lpar'), product = get('comparison-product');
 const rows = get('comparison-rows'), coverage = get('coverage'), chart = get('chart');
 const previous = get('previous'), next = get('next'), range = get('range');
 const pageSize = 48;
 let page = 0;
 function options(select, values) {
   select.replaceChildren(...values.map(([label, value]) => new Option(label, value)));
 }
 const stamp = value => value ? value.replace('T', ' ').replace('+00:00', '') : '—';
 function drawChart(data) {
   chart.replaceChildren();
   const fields = [['dispatch', '#006c67'], ['lac', '#864615']];
   const values = data.flatMap(row => fields.map(([field]) => row[field])).filter(value => value !== null);
   chart.hidden = !values.length;
   if (!values.length) return;
   const max = Math.max(0, ...values.map(Number));
   const x = i => data.length === 1 ? 485 : 68 + i * 810 / (data.length - 1);
   const y = v => 145 - (max ? 110 * Number(v) / max : 0);
   function mark(tag, attrs, label) {
     const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
     for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
     if (label) node.textContent = label;
     chart.append(node);
   }
   for (const value of max ? [0, max / 2, max] : [0]) {
     mark('line', {x1:68, x2:878, y1:y(value), y2:y(value), stroke:'#c7d2d7'});
     mark('text', {x:62, y:y(value)+4, 'text-anchor':'end', 'font-size':12}, value.toPrecision(3));
   }
   mark('text', {x:68, y:20, 'font-size':12}, 'MSU/h');
   mark('text', {x:68, y:174, 'font-size':12}, stamp(data[0].hour_local));
   if (data.length > 1)
     mark('text', {x:878, y:174, 'text-anchor':'end', 'font-size':12}, stamp(data.at(-1).hour_local));
   for (const [field, color] of fields) {
     let path = '', joined = false;
     data.forEach((row, i) => {
       if (row[field] === null) { joined = false; return; }
       path += (joined ? 'L' : 'M') + x(i) + ' ' + y(row[field]) + ' ';
       joined = true;
     });
     mark('path', {d:path, stroke:color, fill:'none', 'stroke-width':2});
     data.forEach((row, i) => {
       if (row[field] === null) return;
       if (field === 'dispatch') mark('circle', {cx:x(i), cy:y(row[field]), r:3, fill:color});
       else mark('rect', {x:x(i)-2.7, y:y(row[field])-2.7, width:5.4, height:5.4,
                         transform:'rotate(45 '+x(i)+' '+y(row[field])+')', fill:color});
     });
   }
 }
 function draw() {
   const selected = report.series.find(row => row.cpc === cpc.value && row.lpar === lpar.value);
   const scope = product.value === '' ? null : report.products[Number(product.value)];
   const hours = (selected?.hours ?? []).map(hour => {
     const context = scope === null || hour.active_products.includes(scope) ? '' :
       hour.unknown_products.includes(scope) ? 'Product activity unknown' : 'Product inactive on this LPAR';
     const dispatch = context ? null : hour.dispatch_msu_per_hour;
     const lac = context ? null : hour.raw_mean_lac_msu_per_hour;
     return {...hour, dispatch, lac,
             status: context || (dispatch === null || lac === null ? hour.issues.join('; ') : 'Compared')};
   });
   const comparables = hours.filter(hour => hour.dispatch !== null && hour.lac !== null).length;
   coverage.textContent = comparables
     ? comparables + ' of ' + hours.length + ' hour starts have both measures in this scope.'
     : 'No comparable hours in this scope.';
   const visible = hours.slice(page * pageSize, (page + 1) * pageSize);
   rows.replaceChildren(...visible.map(item => {
     const tr = document.createElement('tr');
     for (const value of [stamp(item.hour_local), stamp(item.hour_utc), item.dispatch, item.lac, item.status]) {
       const td = document.createElement('td');
       td.textContent = value ?? '—';
       tr.append(td);
     }
     return tr;
   }));
   drawChart(visible);
   previous.disabled = page === 0;
   next.disabled = (page + 1) * pageSize >= hours.length;
   range.textContent = hours.length ? (page * pageSize + 1) + '–' + Math.min((page + 1) * pageSize, hours.length) + ' of ' + hours.length : '';
 }
 function reset() { page = 0; draw(); }
 function lpars() {
   options(lpar, report.series.filter(row => row.cpc === cpc.value).map(row => [row.lpar, row.lpar]));
   reset();
 }
 options(cpc, [...new Set(report.series.map(row => row.cpc))].map(name => [name, name]));
 options(product, [['All LPAR activity', ''], ...report.products.map((name, i) => [name, String(i)])]);
 cpc.addEventListener('change', lpars);
 product.addEventListener('change', reset);
 lpar.addEventListener('change', reset);
 previous.addEventListener('click', () => { page--; draw(); });
 next.addEventListener('click', () => { page++; draw(); });
 lpars();
})();

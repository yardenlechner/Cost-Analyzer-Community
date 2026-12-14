(() => {
 const get = id => document.getElementById(id);
 const report = JSON.parse(get('tfp-data').textContent);
 const select = get('tfp-month');
 const stamp = value => value.replace('T',' ');
 const table = (id, headers, rows) => {
   const grid = document.createElement('table'), header = grid.createTHead().insertRow(), body = grid.createTBody();
   for(const term of headers){
     const th=document.createElement('th');th.scope='col';th.textContent=term;header.append(th);
   }
   for(const row of rows){
     const line=body.insertRow();
     for(const value of row)line.insertCell().textContent=value ?? '—';
   }
   get(id).replaceChildren(grid);
 };
 function draw(){
   const month=report.months.find(s=>s.usage===select.value);
   if(!month)return;
   const basis=month.usage_period==='bmc'?'BMC/SCRT usage period':'Calendar month';
   get('tfp-period').textContent=basis+' (site local) · '+stamp(month.period_start)+' inclusive to '+stamp(month.period_end_exclusive)+' exclusive.';
   const feeOutput=get('tfp-cost-month');
   if(feeOutput){
     const devtest=month.rows.find(row=>row.kind==='DevTest'), fee=devtest.fixed_cost;
     feeOutput.textContent=devtest.name+' · '+month.usage+' · '+(fee.status==='applied'
       ? fee.amount+' '+fee.currency+' · term '+fee.start_usage_month+' inclusive to '+fee.end_usage_month_exclusive+' exclusive'
       : 'No site-supplied fixed cost for this usage month');
   }
   table('tfp-monthly',['Solution','ID','Kind','Metric','Unit','Known evidence value','Complete month value',
      'Observed peak hour(s)','LPARs','Known LPAR-hours','Unresolved LPAR-hours','Outside model LPAR-hours',
      'Expected LPAR-hours','Comparable solution hours','Supplied monthly entitlement','Usage minus entitlement'],
      month.rows.map(r=>[r.name,r.solution_id,r.kind,r.metric,r.unit,r.known_value,r.complete_value,
        r.peak_hours.map(stamp).join(', ')||null,r.member_count,r.known_lpar_hours,r.unresolved_lpar_hours,
        r.outside_model_lpar_hours,r.expected_lpar_hours,r.comparable_hours,r.supplied_monthly_entitlement,r.usage_minus_entitlement]));
   table('tfp-lpars',['CPC','LPAR','Solution','Metric','Known hours','Unresolved hours','Outside model hours'],
      month.lpars.map(r=>[r.cpc,r.lpar,r.name,r.metric,r.known_hours,r.unresolved_hours,r.outside_model_hours]));
 }
 get('tfp-clock').hidden=!report.mixed_writer_clocks;
 select.replaceChildren(...report.months.map(m=>new Option(m.usage,m.usage)));
 select.addEventListener('change',draw);
 draw();
})();

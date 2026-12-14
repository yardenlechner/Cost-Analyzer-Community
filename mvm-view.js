function drawMvm(month,cpcs,monthlyRows){
 const {usage}=month;
 const {configuration,months,csv_header,table_headers}=d.mvm;
 const effective=months.find(item=>item.usage===usage);
 const rows=(effective?.rows ?? []).filter(r=>cpcs.includes(r.cpc));
 const period=effective ?? month;
 $('mvmScope').textContent=rows.length ? (period.usage_period==='bmc'?'BMC/SCRT usage month ':'Site-local calendar usage month ')+usage+' · CPCs: '+[...new Set(rows.map(r=>r.cpc))].join(', ')
   : 'No modeled MVM scope for this usage month and CPC selection.';
 $('mvmPeriod').hidden=false;
 $('mvmPeriod').textContent=usagePeriodText(period);
 const cpcConfig=$('mvmCpcConfiguration');
 const items=cpcs.map(cpc=>{
   const configured=Object.hasOwn(configuration.cpc_months,cpc)?configuration.cpc_months[cpc]:[];
   const status=configured.includes(usage)?'Opted in for '+usage:'Not opted in for '+usage;
   const listed=configured.length?' · Configured usage months: '+configured.join(', '):' · No configured usage months';
   return element('li',cpc+' · '+status+listed);
 });
 cpcConfig.replaceChildren(...(items.length?items:[element('li','No CPC selected.')]));
 $('mvmRosterStatus').textContent=cpcs.some(cpc=>Object.hasOwn(configuration.cpc_months,cpc)&&configuration.cpc_months[cpc].includes(usage))?
   'Declared family roster applied independently to each opted-in CPC and usage month.':
   'Declared family roster (not effective for this selection).';
 $('mvmFamilyConfiguration').replaceChildren(...Object.entries(configuration.families).map(([family,versions])=>{
   const history=configuration.version_months;
   if(!history||!Object.hasOwn(history,family))return element('li',family+' · '+versions.join(', '));
   const roster=history[family][usage];
   return element('li',family+' · '+usage+': '+(roster?roster.join(', '):'No configured roster'));
 }));
 $('mvmAdjustmentNote').hidden=!(d.mvm.gross_before_reductions && rows.length);
 $('mvmPriceNote').hidden=!(d.prices && monthlyRows.some(row=>row.mvm_version));
 const button=$('mvmCsv');button.disabled=!rows.length;
 const viewRows=rows.map(r=>monthlyLocale()?[...r.cells.slice(0,4),...peakPair(r.levels,0,true),...peakPair(r.levels,1,true),
                                             ...r.cells.slice(8).map(monthNumber)]:r.cells);
 table('mvmReport',table_headers,viewRows,'No family or version rows for this selection.');
 button.onclick=()=>downloadCsvText(csv_header+rows.map(row=>row.csv).join(''),'mvm-summary-'+usage+'.csv');
}

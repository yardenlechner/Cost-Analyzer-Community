const containerPeakReport=d.container_peak_report;
const containerState={
  no_declaration:'No declaration',whole_lpar:'LPAR container',collocated:'Collocated container',unassigned:'Unassigned',
  component_not_configured:'Component not configured',component_not_eligible:'Not enabled for this scope',
  site_declared_only:'Site declared only',corroborated:'Source corroborates declaration',
  native_declaration_conflict:'Source contradicts declared native CPC/image',missing_reduction:'Not supplied',supplied:'Supplied',
  conflicting_site_hour:'Conflicting writer clocks',no_applicable_components:'No applicable components',partial:'Partial',
  complete:'Complete',no_tenant_capture:'No bound Tenant capture',missing_local_hour:'No matched writer hour',ambiguous_local_hour:'Ambiguous local hour',
  ambiguous_writer_or_policy:'Ambiguous writer or policy',ambiguous_service_definition:'Ambiguous service definition',
  tenant_policy_does_not_match_writer:'Declared policy does not match writer',measured:'Measured',missing:'Missing',unavailable:'Unavailable'
};
function containerPeakSelect(id,entries) {
 const saved=$(id).value;
 options(id,entries);
 if(entries.some(([k])=>k===saved))$(id).value=saved;
 $(id).disabled=!entries.length;
}
function drawMonthlyContainerPeaks(month,cpcs) {
 const scopes=containerPeakReport.scopes.filter(r=>r.usage_month===month.usage&&cpcs.includes(r.cpc));
 const scopeKey=r=>JSON.stringify([r.cpc,r.product]);
 const scopeName=r=>r.cpc+' · '+(r.product??'All LPARs')+(r.mvm_version?' (standalone MVM version)':'');
 $('monthlyContainerPeaks').hidden=!scopes.length;
 if(!scopes.length)return;
 $('containerPeakBasis').textContent=containerPeakReport.basis+' Component label: '+containerPeakReport.container_component+'.';
 containerPeakSelect('containerPeakScope',scopes.map(r=>[scopeKey(r),scopeName(r)]));
 const label=(key)=>containerState[key]??key;
 const paint=()=>{
   const scope=scopes.find(r=>scopeKey(r)===$('containerPeakScope').value);
   const {occurrences}=scope;
   containerPeakSelect('containerPeakHour',occurrences.map(r=>[r.hour,monthStamp(r.hour)]));
   $('containerPeakCoverage').textContent=scopeName(scope)+' · '+label(scope.coverage_status)+' site-hour coverage · '+scope.covered_hours+' of '+scope.expected_hours+
      ' observed hours · '+scope.excluded_hours+' excluded · '+scope.missing_capacity_hours+' missing capacity · '+
      scope.unknown_activity_hours+' unknown product activity · '+scope.outside_model_hours+' outside model · '+
      occurrences.length+' tied or single observed peak '+(occurrences.length===1?'hour':'hours')+'.'+
      (scope.site_clock_conflict_hours?' Recorded clock conflict in '+scope.site_clock_conflict_hours+
        ' site hour(s) of this CPC/month. The modeled monthly ranking is not a physically verified peak.':'');
   const paintHour=()=>{
     const occurrence=occurrences.find(r=>r.hour===$('containerPeakHour').value);
     const rows=occurrence?.rows??[];
     $('containerPeakSelected').textContent=occurrence?
       (occurrence.occurrence_status==='known_inactive'?'Known inactive product, modeled R4HA: ':'Observed gross R4HA: ')+monthNumber(occurrence.peak_r4ha_msu)+' MSU · Site-local hour starting '+monthStamp(occurrence.hour)+
       (occurrence.clock_status==='conflicting_site_hour'?' · Conflicting source clocks, reductions and Tenant binding withheld':''):
       'No observed peak for this CPC / product.';
     table('containerPeakLpars',['Eligible LPAR','Container kind','Solution ID','Site display name','CONTAINER source line','Declared native CPC / image','Identity evidence','Raw LPAR R4HA (MSU)',
       'Container-only reduction (R4HA MSU)','Container status','Source Container amount not applied (R4HA MSU)',
       'Combined reduction (R4HA MSU)','Combined status','Enabled components','Missing components'],
       rows.map(r=>[r.lpar,label(r.kind),r.solution_id,r.solution_name,r.command_line,
         r.declared_native_cpc?[r.declared_native_cpc,r.declared_native_image].join(' / '):null,label(r.declaration_identity_status),monthNumber(r.raw_lpar_r4ha_msu),monthNumber(r.container_r4ha_reduction_msu),
         label(r.container_status),monthNumber(r.ineligible_source_container_msu),monthNumber(r.combined_reduction_msu),
         label(r.combined_status),r.eligible_components.join(', '),r.missing_components.join(', ')]),
       occurrence?'No eligible LPARs in this observed occurrence.':'No selected peak occurrence.');
     const tenants=rows.flatMap(r=>r.tenant_observations.map(t=>[r.lpar,r.solution_id,r.solution_name,t.policy,t.tenant_class,monthStamp(t.hour_utc,{utc:true}),
       label(t.observation_status),...[t.gp_seconds,t.million_su,t.known_gp_seconds,t.known_million_su].map(monthNumber),
       t.expected_intervals==null?null:t.measured_intervals+' / '+t.expected_intervals,t.sid,t.issues.join(', ')]));
     $('containerPeakTenantsBox').hidden=!tenants.length;
     if(tenants.length)table('containerPeakTenants',['LPAR','Solution ID','Site display name','Mapped WLM policy','Mapped Tenant report class',
         'Matched writer hour (UTC)','Observation','GP seconds','Million SU','Known GP seconds','Known million SU',
         'Measured intervals','Writer SID','Evidence issues'],tenants);
     $('containerPeakCsv').onclick=()=>containerPeakCsv(scope,occurrence);
   };
   $('containerPeakHour').onchange=paintHour;
   paintHour();
 };
 $('containerPeakScope').onchange=paint;
 paint();
}
function containerPeakCsv(scope,occurrence){
 const fields=containerPeakReport.csv_fields,context={...scope,container_component:containerPeakReport.container_component};
 const rows=occurrence?[{...context,...occurrence,record:'peak'}]:[{...context,record:'no_peak'}];
 for(const r of occurrence?.rows??[]){
   rows.push({...context,...occurrence,...r,record:'lpar'});
   for(const t of r.tenant_observations)rows.push({...context,...occurrence,lpar:r.lpar,kind:r.kind,solution_id:r.solution_id,
     solution_name:r.solution_name,...t,record:'tenant'});
 }
 downloadCsv(fields,rows.map(row=>fields.map(key=>Array.isArray(row[key])?JSON.stringify(row[key]):row[key])),
             'monthly-container-peaks-'+scope.usage_month+'.csv');
}

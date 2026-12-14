const plexStatus={
 rankable:'Rankable',
 active:'Rankable (active)',
 inactive:'Rankable (inactive)',
 unresolved:'Unresolved member evidence',
 excluded:'Excluded',
 no_membership:'No effective membership',
 missing_capacity:'Missing capacity',
 unknown_activity:'Unknown activity',
 not_applicable:'MVM not configured for this CPC and usage month',
 nonmember:'Not a member'
};
const plexLabel=plex=>plex.name+' · '+(plex.family==null?plex.product:plex.family+' (MVM family)');
const plexKey=plex=>JSON.stringify([plex.name,plex.family==null?'product':'family',plex.family??plex.product]);
const plexBasis=plex=>plex?.family==null?d.pricing_plex.basis:d.pricing_plex.family_basis;
const plexPricing=plex=>plex?.family==null?d.pricing_plex.native_pricing:d.pricing_plex.family_native_pricing;
const plexClock={
 verified_utc:'Writer UTC starts agree',
 site_clock_assumption:'Declared site clock (writer evidence incomplete)',
 conflicting_writer_clock:'Conflicting or ambiguous writer clocks',
 not_evaluated:'No effective membership'
};
function plexTier(levels){
 return new Map(levels.flatMap((entry,index)=>entry[1].map(hour=>[hour,index===0?'First peak':'Second distinct'])));
}
const plexPeakMarker={cpc_peak:'CPC peak',multiplex_peak:'Multiplex peak',both:'Both'};
const plexPeakCoverage={full:'Full scheduled rank coverage',partial:'Observed from partial rank coverage',
                        no_rankable_observations:'No rankable observations'};
const plexCpcExportHeaders=['CPC peak coverage','CPC highest observed MSU','CPC first peak site hour',
 'CPC tied peak site hours','Effective CPC scheduled hours','CPC rankable hours','CPC unresolved hours',
 'CPC excluded hours','CPC hours outside model','CPC writer clock conflict hours','CPC ranked on declared clock',
 'CPC clock evidence','CPC equivalent UTC hour start'];
function plexCpcExportFields(info,clock){
 return [plexPeakCoverage[info?.coverage],info?.peak_msu,info?.first_peak_hour==null?null:stamp(info.first_peak_hour),
  info?.peak_hours==null?null:JSON.stringify(info.peak_hours),info?.scheduled_hours,info?.rankable_hours,
  info?.unresolved_hours,info?.excluded_hours,info?.outside_model_hours,info?.writer_clock_conflict_hours,
  info?.rankable_on_declared_clock_hours,plexClock[clock?.status],clock?.hour_utc];
}
function plexCpcEvidence(part,clock){
 return clock?.status==='conflicting_writer_clock'?'Withheld due to conflicting writer clocks':plexStatus[part.status];
}
function exportPricingPlex(month,plex){
 const tiers=plexTier(plex.levels);
 const family=plex.family!=null;
 const scopeHeaders=family?['Family','Version products']:['Product'];
 const scopeFields=family?[plex.family,JSON.stringify(plex.versions)]:[plex.product];
 const headers=['Usage month',...usagePeriodHeaders,'PricingPlex',...scopeHeaders,'Source basis','Native pricing',
  'Site hour start','Effective CPCs',...(family?['Coincidence clock','Equivalent UTC hour start']:[]),
  'Aggregate status','Aggregate MSU','Peak tier','Evidence scope',
  'CPC','CPC evidence','CPC contribution MSU',...(family?['Eligible LPAR contributions MSU']:[]),'Scheduled hours in selected usage month',
  'Rankable scheduled hours','Unresolved scheduled hours','Fully excluded scheduled hours',
  'Scheduled outside model hours','Hours with no effective membership',
  ...(family?['Writer clock conflict hours','Rankable hours on declared clock']:[]),
  'Peak indicator','Multiplex peak coverage',...plexCpcExportHeaders,
  ...(!family?['Coincidence clock','Equivalent UTC hour start','Writer clock conflict hours','Rankable hours on declared clock']:[])];
 const metadata=[month.usage,...usagePeriodFields(month),plex.name,...scopeFields,plexBasis(plex),plexPricing(plex)];
 const coverage=[plex.scheduled_hours,plex.rankable_hours,plex.unresolved_hours,plex.excluded_hours,
                 plex.outside_model_hours,plex.no_membership_hours,
                 ...(family?[plex.writer_clock_conflict_hours,plex.rankable_on_declared_clock_hours]:[])];
 const rows=plex.hours.flatMap(hour=>{
   const clock=family?[plexClock[hour.clock.status],hour.clock.hour_utc]:[];
   const key=[...metadata,stamp(hour.hour),JSON.stringify(hour.members),...clock,plexStatus[hour.status]];
   const tier=tiers.get(hour.hour);
   const comparisonCoverage=plexPeakCoverage[plex.peak_coverage];
   const productClock=family?[]:[plexClock[hour.clock.status],hour.clock.hour_utc,
                                  plex.writer_clock_conflict_hours,plex.rankable_on_declared_clock_hours];
   return [
     [...key,hour.msu,tier,'Plex aggregate',null,null,null,...(family?[null]:[]),...coverage,
      plexPeakMarker[hour.peak_indicator],comparisonCoverage,...plexCpcExportFields(null,null),...productClock],
     ...plex.cpcs.map(cpc=>{
       const part=hour.contributors[cpc], individual=hour.cpc_clocks[cpc];
       const withheld=individual?.status==='conflicting_writer_clock';
       const lpars=family?[withheld||part.lpars==null?null:JSON.stringify(part.lpars)]:[];
       return [...key,null,tier,'CPC contribution',cpc,plexCpcEvidence(part,individual),withheld?null:part.msu,...lpars,...coverage,
        plexPeakMarker[hour.cpc_peak_indicators[cpc]],comparisonCoverage,
        ...plexCpcExportFields(plex.cpc_peaks[cpc],individual),...productClock];
     })
   ];
 });
 downloadCsv(headers,rows,'pricing-plex-'+(family?'mvm-family-':'')+month.usage+'.csv');
}
function drawPricingPlex(month,cpcs){
 const scopes=d.pricing_plex.months.find(m=>m.usage===month.usage)?.rows??[];
 const control=$('plexScope'), button=$('plexCsv'), saved=control.value;
 options('plexScope',scopes.map(scope=>[plexKey(scope),plexLabel(scope)]));
 $('plexScopeLabel').textContent=d.pricing_plex.family_basis?'PricingPlex and product or MVM family':'PricingPlex and product';
 if(scopes.some(scope=>plexKey(scope)===saved))control.value=saved;
 control.disabled=!scopes.length;
 function show(){
  const scope=scopes.find(plex=>plexKey(plex)===control.value);
  $('plexBasis').textContent=scope?plexBasis(scope):'';
  $('plexPricing').textContent=scope?plexPricing(scope):'';
  button.disabled=true;
  button.onclick=null;
  $('plexBody').hidden=true;
  if(!scope){
   $('plexScopeNote').textContent='No membership is configured for this usage month.';
   return;
  }
  const missing=scope.month_members.filter(cpc=>!cpcs.includes(cpc));
  if(missing.length){
   $('plexScopeNote').textContent=plexLabel(scope)+' · Select the other effective CPCs to view or export this plex: '+missing.join(', ');
   return;
  }
  $('plexScopeNote').textContent=plexLabel(scope);
  $('plexVersions').hidden=scope.family==null;
  $('plexVersions').textContent=scope.family==null?'':!scope.versions.length?'No version roster for this usage month.':'Version products: '+scope.versions.join(', ')+'. Each eligible LPAR contributes once.';
  $('plexBody').hidden=false;
  $('plexPeriod').textContent=usagePeriodText(month);
  $('plexPeakBasis').textContent=d.pricing_plex.peak_indicator_basis;
  $('plexCoverage').textContent=plexPeakCoverage[scope.peak_coverage]+' · '+monthNumber(scope.rankable_hours)+' / '+monthNumber(scope.scheduled_hours)+' scheduled hours rankable'
       +' · '+monthNumber(scope.unresolved_hours)+' unresolved · '+monthNumber(scope.excluded_hours)+' fully excluded'
       +' · '+monthNumber(scope.outside_model_hours)+' scheduled outside the model · '+monthNumber(scope.no_membership_hours)+' with no effective membership'
       +' · '+monthNumber(scope.writer_clock_conflict_hours)+' writer clock conflicts · '
       +monthNumber(scope.rankable_on_declared_clock_hours)+' ranked on declared clock';
  const hourList=hours=>hours.map(hour=>monthStamp(hour)).join(monthlyLocale()?'; ':', ');
  table('plexPeaks',['Observed level','MSU','Hours at value','Site hour start(s)'],
     scope.levels.map(([value,hours],index)=>[index===0?'First peak':'Second distinct',monthNumber(value),monthNumber(hours.length),hourList(hours)]),
     'No rankable aggregate observations.');
  table('plexCpcPeaks',['CPC','Highest observed MSU','First at that value','Site hour start(s)','Rankable / scheduled','Coverage',
       'Unresolved','Excluded','Outside model','Writer clock conflicts','Ranked on declared clock'],
     Object.entries(scope.cpc_peaks).map(([cpc,peak])=>[
      cpc,monthNumber(peak.peak_msu),peak.first_peak_hour==null?'—':monthStamp(peak.first_peak_hour),hourList(peak.peak_hours),
      monthNumber(peak.rankable_hours)+' / '+monthNumber(peak.scheduled_hours),plexPeakCoverage[peak.coverage],
      monthNumber(peak.unresolved_hours),monthNumber(peak.excluded_hours),monthNumber(peak.outside_model_hours),
      monthNumber(peak.writer_clock_conflict_hours),monthNumber(peak.rankable_on_declared_clock_hours)
     ]),'No effective CPCs.');
  table('plexPeakContributions',['Multiplex peak site hour','CPC','Contribution MSU','Evidence','Peak indicator'],
     scope.hours.filter(hour=>hour.peak_indicator==='multiplex_peak').flatMap(hour=>hour.members.map(cpc=>[
      monthStamp(hour.hour),cpc,monthNumber(hour.contributors[cpc].msu),
      plexCpcEvidence(hour.contributors[cpc],hour.cpc_clocks[cpc]),plexPeakMarker[hour.cpc_peak_indicators[cpc]]
     ])),'No rankable Multiplex peak.');
  table('plexMembership',['In-period start (inclusive)','In-period end (exclusive)','CPCs'],
     scope.membership.map(entry=>[monthStamp(entry.start),monthStamp(entry.end),entry.cpcs.join(', ')]),'No effective membership.');
  const tiers=plexTier(scope.levels);
  const family=scope.family!=null;
  table('plexHours',['Site hour start','Peak tier','Aggregate MSU','Aggregate status','Coincidence clock',...scope.cpcs],
     scope.hours.map(hour=>[monthStamp(hour.hour),tiers.get(hour.hour),monthNumber(hour.msu),plexStatus[hour.status],
      plexClock[hour.clock.status]+(hour.clock.hour_utc?' · '+monthStamp(hour.clock.hour_utc,{utc:true}):''),...scope.cpcs.map(cpc=>{
       const part=hour.contributors[cpc], clock=hour.cpc_clocks[cpc];
       if(part.msu==null || clock?.status==='conflicting_writer_clock')return plexCpcEvidence(part,clock);
       const marker=plexPeakMarker[hour.cpc_peak_indicators[cpc]];
       const lpars=family?Object.entries(part.lpars??{}).map(([lpar,value])=>lpar+' '+monthNumber(value)).join(', '):'';
       return [monthNumber(part.msu)+' MSU',marker,family?(lpars||plexStatus[part.status]):null].filter(Boolean).join(' · ');
     })]),'No modeled hours in scope.');
  button.disabled=!scope.hours.length;
  button.onclick=()=>exportPricingPlex(month,scope);
 }
 control.onchange=show;
 show();
}

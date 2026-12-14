// Each member timeline uses the same contiguous site-hour order as the CPC selector.
const activityTrace=d.activity_trace;
options('activityProduct',activityTrace.products.map((name,i)=>[i,name]));
$('activityProduct').onchange=detail;

function showActivity(hour,index){
 const {products,rules,members,complete}=activityTrace;
 const i=Number($('activityProduct').value), product=products[i], rule=rules[i];
 const exclusion=decisionFor(hour,product);
 const eligible=Object.hasOwn(hour.product_means,product)?hour.product_means[product]:null;
 const raw=exclusion?exclusion.raw_product_msu:eligible;
 const basis=rule.members
   ? 'NO89 '+(rule.line?'command line '+rule.line:'model declaration')+' · '+(Array.isArray(rule.members)?'selected members':rule.members)
   : '89-1 owner '+rule.owner+' · product IDs '+rule.ids.join(', ')+' · accepted flags '+rule.flags.join(', ');
 $('activityRule').textContent=basis+' · Extract completeness '+(complete?'confirmed':'unconfirmed');
 const reasons={
   matching_registration:'Matching 89-1 registration',
   no89_declaration:'NO89 declaration',
   complete_extract_no_matching_registration:'Complete 89-1 extract without a matching registration',
   missing_recording_coverage:'Missing 89-1 recording coverage',
   extract_completeness_unconfirmed:'Extract completeness unconfirmed',
   unreviewed_registration_flags:'Unreviewed 89-1 flags',
   no_system_mapping:'No SID/system mapping'
 };
 const gaps=[], unknown=[];
 const rows=members.filter(m=>m.cpc===hour.cpc).map(({lpar,system,hours})=>{
   const evidence=hours[index], entry=evidence[i+1];
   const [code,line]=Array.isArray(entry)?entry:[entry];
   const [state,reason,id,flags]=activityTrace.decisions[code];
   const measured=Object.hasOwn(hour.lpar_means,lpar);
   if(!measured)gaps.push(lpar);
   if(state==null)unknown.push(lpar);
   const matched=Object.entries(exclusion?.matches??{}).filter(([,lpars])=>lpars.includes(lpar))
     .map(([n])=>'#'+n+(d.exclusion_source_lines?.[n]?' · lines '+d.exclusion_source_lines[n]:''));
   const withheld=exclusion?.withheld_active_lpars.includes(lpar);
   const status=withheld?'Withheld by EXCLUDE89':state===0?'Inactive':eligible==null?'Unresolved':'Eligible';
   const declared=rule.members==='ALL'||(Array.isArray(rule.members)&&rule.members.some(([c,l])=>c===hour.cpc&&l===lpar));
   const source=rule.members?(declared?'Declared member':'Outside declaration'):
     line?'registrations.csv line '+line+' · '+id+' · flags '+flags:null;
   return [lpar,measured?hour.lpar_means[lpar]:null,state==null?'Unknown':state?'Active':'Inactive',
           status,status==='Eligible'?hour.lpar_means[lpar]:null,matched.join(', ')||null,reasons[reason],
           source,system?.join(' / '),measured?'Complete':'Missing capacity',system?(evidence[0]?'Full hour':'Incomplete or missing'):'Unmapped',reason];
 });
 const outcome=[hour.cpc,stamp(hour.hour),product,'Raw product MSU '+fmt(raw),'Eligible MSU '+fmt(eligible)];
 if(gaps.length)outcome.push('Missing capacity on '+gaps.join(', '));
 if(unknown.length)outcome.push('Unknown activity on '+unknown.join(', '));
 if(exclusion)outcome.push(decisions[exclusion.status]);
 $('activityOutcome').textContent=outcome.join(' · ');
 const headers=['LPAR','Raw MSU','Activity','Peak eligibility','Eligible MSU','EXCLUDE89 matches','Decision','Evidence','SID / system','70-1 capacity','89-1 recording','Audit reason'];
 table('activityRows',headers,rows,'No modeled members.');
 $('activityExport').onclick=()=>downloadCsv(
   ['CPC','Site hour start','Product','Activity rule','Extract complete','Raw product MSU','Eligible product MSU','Hour outcome',...headers],
   rows.map(row=>[hour.cpc,hour.hour,product,basis,complete,raw,eligible,outcome.slice(5).join(' · '),...row]),
   'product-activity-evidence.csv');
}

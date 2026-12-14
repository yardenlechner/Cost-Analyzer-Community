// Fixed-base tariffs price exact finite decimals instead of JS numeric approximations.
// One pair holds a signed coefficient and the number of decimal places.
function decimal(value){
 const [mantissa, exponent='0']=String(value).toLowerCase().split('e');
 const [whole, fraction='']=mantissa.split('.');
 return [BigInt(whole+fraction),fraction.length-Number(exponent)];
}
const zeroDecimal=[0n,0];
function decimalAdd(a,b,subtract=false){
 const places=Math.max(a[1],b[1]);
 return [a[0]*10n**BigInt(places-a[1])+(subtract?-1n:1n)*b[0]*10n**BigInt(places-b[1]),places];
}
function decimalProduct(a,b){
 return [a[0]*b[0],a[1]+b[1]];
}
function decimalText(pair){
 const [number,places]=pair;
 if(number===0n)return '0';
 const sign=number<0n?'-':'', digits=(number<0n?-number:number).toString();
 if(places<=0)return sign+digits+'0'.repeat(-places);
 const padded=digits.padStart(places+1,'0');
 const fraction=padded.slice(-places).replace(/0+$/,'');
 return sign+padded.slice(0,-places)+(fraction?'.'+fraction:'');
}
const decimalDifference=(left,right)=>decimalText(decimalAdd(decimal(left),decimal(right),true));
const decimalLess=(left,right)=>decimalAdd(left,right,true)[0]<0n;
const quarterDecimal=decimal('0.25');
function exactTierCharge(peak,tariff){
 if(peak.first===null)return '0';
 const usage=decimal(peak.msu);
 let total=tariff.base_if_active===undefined?zeroDecimal:decimal(tariff.base_if_active), lower=zeroDecimal;
 for(const band of tariff.bands){
  const upper=band.up_to===null?usage:decimal(band.up_to);
  const boundary=decimalLess(usage,upper)?usage:upper;
  if(decimalLess(lower,boundary)){
   total=decimalAdd(total,decimalProduct(decimalAdd(boundary,lower,true),decimal(band.rate)));
  }
  lower=upper;
 }
 return decimalText(total);
}
function exactSeries(steps=[]){
 const series=initial.map((entry,index)=>({...entry,values:data.exact_values[index].map(decimal)}));
 for(const step of steps){
  // The ordinary replay has already checked operation validity and range.
  const from=series.find(s=>identity(s)===step.key);
  if(step.op==='shift'){
   const output=from.values.map(()=>zeroDecimal);
   from.values.forEach((value,i)=>{
    if(value[0]===0n)return;
    const target=i+step.n;
    if(target<0||target>=output.length)throw Error('Nonzero work would leave the supplied period');
    output[target]=value;
   });
   from.values=output;
  }else{
   const factor=decimal(step.n);
   factor[1]+=2;
   if(step.op==='scale'){
    from.values=from.values.map(value=>decimalProduct(value,factor));
   }else{
    const [cpc,lpar]=JSON.parse(step.dest);
    let to=series.find(row=>row.cpc===cpc&&row.lpar===lpar&&row.workload===from.workload);
    if(!to){
     to={cpc,lpar,workload:from.workload,values:from.values.map(()=>zeroDecimal)};
     series.push(to);
    }
    from.values=from.values.map((value,i)=>{
     const move=decimalProduct(value,factor);
     to.values[i]=decimalAdd(to.values[i],move);
     return decimalAdd(value,move,true);
    });
   }
  }
 }
 return series;
}

// Both hourly charts export the exact points and ordered visible series passed to the plot.
const monthlyChartCsvHeaders=[
 'usage_month','usage_period','period_start_local','period_end_local_exclusive','cpc','chart_product',
 'hour_local','series_order','series_kind','series_name','series_product','series_lpar','state','value_msu',
 'report_locale','hour_display','value_display'
];
function monthlyChartCsvRows({month,cpc,product,points,series,hour}){
 const scope=[month.usage,month.usage_period,month.period_start,month.period_end_exclusive,cpc,product];
 const locale=monthlyLocale()||'default';
 return points.flatMap(p=>{
   const clock=hour(p), shownClock=monthStamp(clock);
   return series.map((s,i)=>{
     const value=s.value(p);
     return [...scope,clock,i+1,s.kind,s.name,s.product,s.lpar,s.status(p),value,locale,shownClock,monthNumber(value)];
   });
 });
}

// Wrap the full label rather than cropping or shrinking it when chart identifiers are long.
function monthlyChartWrap(context,text,width){
 const lines=[];
 let line='';
 for(const word of String(text).split(/\s+/u)){
   if(line && context.measureText(line+' '+word).width<=width){line+=' '+word;continue}
   if(line)lines.push(line);
   line='';
   if(context.measureText(word).width<=width){line=word;continue}
   for(const ch of word){
     if(line && context.measureText(line+ch).width>width){lines.push(line);line=''}
     line+=ch;
   }
 }
 return [...lines,line];
}

async function monthlyChartPng({chart,month,cpc,product,title,points,series,hour}){
 const {width,height}=chart.viewBox.baseVal;
 const image=new Image();
 const svg=chart.cloneNode(true);
 svg.setAttribute('width',width);
 svg.setAttribute('height',height);
 svg.setAttribute('font-family','system-ui, sans-serif');
 const source='data:image/svg+xml;charset=utf-8,'+encodeURIComponent(new XMLSerializer().serializeToString(svg));
 const canvas=document.createElement('canvas'), measure=canvas.getContext('2d');
 if(!measure||!width||!height)throw new Error('No chart area');
 const margin=20, small='14px system-ui, sans-serif', heading='600 19px system-ui, sans-serif';
 measure.font=heading;
 const top=monthlyChartWrap(measure,'MLC Monthly Summary · '+title,width-2*margin);
 measure.font=small;
 const detail=[
   'Usage month '+month.usage+' · '+cpc+(product!=null?' · '+product:''),
   usageBasis(month)+' · '+monthStamp(month.period_start)+' inclusive to '+monthStamp(month.period_end_exclusive)+' exclusive',
   'Modeled site hours · '+monthStamp(hour(points[0]))+' to '+monthStamp(hour(points.at(-1)))
 ].flatMap(text=>monthlyChartWrap(measure,text,width-2*margin));
 const cols=width>=600?2:1, colWidth=(width-2*margin)/cols;
 const legend=series.map(s=>({s,lines:monthlyChartWrap(measure,s.name,colWidth-48)}));
 const legendRows=[];
 for(let i=0;i<legend.length;i+=cols)legendRows.push(legend.slice(i,i+cols));
 const rowHeights=legendRows.map(row=>Math.max(...row.map(item=>item.lines.length))*19+6);
 const chartY=margin+top.length*25+detail.length*19+8;
 const legendY=chartY+height+15;
 const canvasHeight=legendY+rowHeights.reduce((total,value)=>total+value,0)+margin;
 const scale=Math.min(2,Math.floor(8192/Math.max(width,canvasHeight)));
 if(scale<1)throw new Error('Too many labels for one image. Hide some series and try again.');
 canvas.width=width*scale;canvas.height=canvasHeight*scale;
 const context=canvas.getContext('2d');
 context.scale(scale,scale);
 context.fillStyle='#fff';
 context.fillRect(0,0,width,canvasHeight);
 context.fillStyle='#243846';
 context.textBaseline='top';
 context.font=heading;
 top.forEach((line,i)=>context.fillText(line,margin,margin+i*25));
 context.font=small;
 detail.forEach((line,i)=>context.fillText(line,margin,margin+top.length*25+i*19));

 const loaded=new Promise((resolve,reject)=>{
   image.onload=resolve;
   image.onerror=()=>reject(new Error('The chart image could not be rendered.'));
 });
 // data: works with the hosted report sandbox's img-src and makes the raster self-contained.
 image.src=source;
 await loaded;
 context.drawImage(image,0,chartY,width,height);
 let y=legendY;
 legendRows.forEach((row,i)=>{
   row.forEach(({s,lines},j)=>{
     const x=margin+j*colWidth;
     context.beginPath();context.strokeStyle=s.color;context.lineWidth=s.width;
     context.setLineDash(s.dash?s.dash.trim().split(/\s+/).map(Number):[]);
     context.moveTo(x,y+7);context.lineTo(x+30,y+7);context.stroke();
     lines.forEach((line,k)=>context.fillText(line,x+38,y+k*19));
   });
   y+=rowHeights[i];
 });
 return new Promise((resolve,reject)=>canvas.toBlob(blob=>blob&&blob.type==='image/png'?resolve(blob):
   reject(new Error('The browser could not create a PNG.')),'image/png'));
}

function bindMonthlyChartExport({csvButton,pngButton,notice,kind,hour=p=>p.h.hour,...scope}){
 const {cpc,month,points,series}=scope;
 const ready=points.length>0&&series.length>0;
 csvButton.disabled=pngButton.disabled=!ready;
 notice.textContent='';
 const cpcPart=cpc.replace(/[^a-zA-Z0-9_-]+/g,'-').slice(0,60)||'cpc';
 const file='mlc-'+kind+'-'+month.usage+'-'+cpcPart;
 csvButton.onclick=ready?()=>{
   downloadCsv(monthlyChartCsvHeaders,monthlyChartCsvRows({...scope,hour}),file+'.csv');
 }:null;
 async function saveImage(){
   pngButton.disabled=true;
   notice.textContent='Preparing chart PNG…';
   try{
     const blob=await monthlyChartPng({...scope,hour});
     const url=URL.createObjectURL(blob), link=element('a');
     link.download=file+'.png';link.href=url;
     document.body.append(link);link.click();link.remove();
     setTimeout(()=>URL.revokeObjectURL(url),1000);
     if(pngButton.onclick===saveImage)notice.textContent='';
   }catch(error){
     if(pngButton.onclick===saveImage)notice.textContent='PNG export did not finish. '+error.message;
   }finally{
     if(pngButton.onclick===saveImage)pngButton.disabled=false;
   }
 }
 pngButton.onclick=ready?saveImage:null;
}

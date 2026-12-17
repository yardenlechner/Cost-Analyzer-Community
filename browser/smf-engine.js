/* Local SMF decoder. JS port of framing.py, smf70.py, smf72.py, smf89.py, smf30.py and historical_caps.py. */
(function(root) {
"use strict";
const CP037="\u0000\u0001\u0002\u0003\u009c\t\u0086\u007f\u0097\u008d\u008e\u000b\f\r\u000e\u000f\u0010\u0011\u0012\u0013\u009d\u0085\b\u0087\u0018\u0019\u0092\u008f\u001c\u001d\u001e\u001f\u0080\u0081\u0082\u0083\u0084\n\u0017\u001b\u0088\u0089\u008a\u008b\u008c\u0005\u0006\u0007\u0090\u0091\u0016\u0093\u0094\u0095\u0096\u0004\u0098\u0099\u009a\u009b\u0014\u0015\u009e\u001a \u00a0\u00e2\u00e4\u00e0\u00e1\u00e3\u00e5\u00e7\u00f1\u00a2.<(+|&\u00e9\u00ea\u00eb\u00e8\u00ed\u00ee\u00ef\u00ec\u00df!$*);\u00ac-/\u00c2\u00c4\u00c0\u00c1\u00c3\u00c5\u00c7\u00d1\u00a6,%_>?\u00f8\u00c9\u00ca\u00cb\u00c8\u00cd\u00ce\u00cf\u00cc`:#@'=\"\u00d8abcdefghi\u00ab\u00bb\u00f0\u00fd\u00fe\u00b1\u00b0jklmnopqr\u00aa\u00ba\u00e6\u00b8\u00c6\u00a4\u00b5~stuvwxyz\u00a1\u00bf\u00d0\u00dd\u00de\u00ae^\u00a3\u00a5\u00b7\u00a9\u00a7\u00b6\u00bc\u00bd\u00be[]\u00af\u00a8\u00b4\u00d7{ABCDEFGHI\u00ad\u00f4\u00f6\u00f2\u00f3\u00f5}JKLMNOPQR\u00b9\u00fb\u00fc\u00f9\u00fa\u00ff\\\u00f7STUVWXYZ\u00b2\u00d4\u00d6\u00d2\u00d3\u00d50123456789\u00b3\u00db\u00dc\u00d9\u00da\u009f";
let characters = CP037;
const character = byte => {
  const value = characters[byte];
  if (value === null) throw new Error("Undefined EBCDIC character");
  return value;
};
const HOUR=3600000, DAY=86400000, MAX_BYTES=128*1024*1024;
const fail=s=>{throw new Error(s);};
const assert=(test, msg)=>{if(!test)fail(msg);};
const u16=(b,p)=>b[p]*256+b[p+1];
const u32=(b,p)=>b[p]*16777216+b[p+1]*65536+b[p+2]*256+b[p+3];
const hex=b=>Array.from(b,v=>v.toString(16).padStart(2,"0")).join("");
const word=(b,p)=>{let n=0n;for(let i=0;i<8;i++)n=(n<<8n)+BigInt(b[p+i]);return n;};
const txt=(b,p,n,trim=false)=>{
  let s=""; for(let i=p;i<p+n;i++)s+=character(b[i]);
  return trim?s.replace(/^ +| +$/g,"").replace(/[\u0000-\u001f\u007f-\u009f]/g,""):s.replace(/[ \u0000]+$/,"");
};
const leap=y=>y%4===0&&(y%100!==0||y%400===0);
const date=(s,t)=>{
  const y=1900+Number(s.slice(1,4)), d=Number(s.slice(4,7));
  assert(s[0]==="0"&&d>=1&&d<=365+Number(leap(y))&&t>=0&&t<DAY,"Invalid date or time");
  return Date.UTC(y,0,1)+(d-1)*DAY+t;
};
const packed=(b,p)=>{
  const s=hex(b.subarray(p,p+4));
  assert(/^\d{7}f$/.test(s),"Malformed RMF date or duration field");
  return s.slice(0,7);
};
const rmfTime=(b,p)=>{
  const t=packed(b,p+10), d=packed(b,p+14), s=packed(b,p+18);
  const h=+t.slice(1,3), m=+t.slice(3,5), sec=+t.slice(5), span=+s.slice(2,4);
  const duration=(+s.slice(0,2)*60+span)*1000+ +s.slice(4);
  assert(t[0]==="0"&&h<24&&m<60&&sec<60&&span<60&&duration>0,"Invalid RMF time or duration");
  return [date(d,(h*3600+m*60+sec)*1000),duration];
};
const stamp=(b,p,t=p+4)=>date(packed(b,p),10*u32(b,t));
const iso=t=>new Date(t).toISOString().slice(0,23).replace(/\.000$/,"");
const triplet=(b,p)=>[u32(b,p),u16(b,p+4),u16(b,p+6)];
const bounds=(b,sections,head,min=[])=>{
  const spans=[];
  for(const [i,[p,s,n]] of sections.entries())if(n){
    assert(s>0&&s>=(min[i]||0)&&p>=head&&p+s*n<=b.length,"Invalid section offset or length");
    spans.push([p,p+s*n]);
  }
  spans.sort((a,b)=>a[0]-b[0]);
  assert(spans.every(([start],i)=>!i||start>=spans[i-1][1]),"Overlapping SMF sections");
};
const rmfDirectory=(b,min)=>{
  const count=u16(b,24), end=28+8*count;
  assert(count>=min&&end<=b.length,"Truncated or invalid RMF section directory");
  const sections=Array.from({length:count},(_,i)=>triplet(b,28+8*i));
  bounds(b,sections,end);
  return sections;
};
const single=([p,s,n],min)=>{
  assert(n===1&&s>=min,"A required RMF section is missing, duplicated or too short");
  return p;
};
function hfp(b,p){
  const n=word(b,p), mantissa=n&((1n<<56n)-1n);
  assert(!(n>>63n)||!mantissa,"Negative processor counter");
  return Number(mantissa)*2**(4*(Number((n>>56n)&127n)-64)-56);
}
function writerSid(b){
  const sid=Array.from(b.subarray(14,18),byte=>character(byte)).join("").replace(/^ +| +$/g,"");
  // Match str.isprintable() over CP037, including NBSP and soft hyphen.
  return /[\u0000-\u001f\u007f-\u00a0\u00ad]/.test(sid)?"":sid;
}
function parse70(b,mapping){
  assert(b.length>=44&&txt(b,18,4,true)==="RMF","Invalid RMF 70-1 header");
  const s=rmfDirectory(b,2), p=single(s[0],76), c=single(s[1],40);
  assert(!u16(b,p+74),"Application-level split RMF records are unsupported");
  assert(b[c+5]&16,"Unsupported legacy LAC format");
  const [start,duration]=rmfTime(b,p), sid=txt(b,14,4,true);
  let cpc="", lpar="", part=null;
  const parts=[];
  if(s[4]){
    const [o,w,n]=s[4]; assert(!n||w>=9,"Truncated PR/SM section");
    for(let i=0;i<n;i++){
      const x=o+w*i, name=txt(b,x,8,true);
      if(b[x+8]===b[p+50]&&name&&name!=="PHYSICAL")parts.push([name,x,w]);
    }
  }
  if(parts.length===1){lpar=parts[0][0];part=parts[0].slice(1);}
  if(s[1][1]>=94){
    const plant=txt(b,c+74,4,true), serial=txt(b,c+78,16,true), kind=u16(b,c);
    if(kind&&/^[a-z0-9]+$/i.test(plant)&&/^[a-z0-9]+$/i.test(serial)&&!/^0+$/.test(serial))
      cpc=hex(b.subarray(c,c+2)).toUpperCase()+"-"+plant+"-"+serial;
  }
  if(mapping){
    assert(mapping.has(sid),"No mapping for SID: "+sid);
    [cpc,lpar]=mapping.get(sid);
  }
  const limitIssues=[]; let dc=null, groupState="unknown", group=null, groupLimit=null, partFlags=null;
  if(part){
    const [o,w]=part;
    if(w>=10){
      partFlags=b[o+9];
      if(partFlags&2)limitIssues.push("defined_capacity_changed_within_interval");
      if(partFlags&0x80)limitIssues.push("partition_activation_changed");
      if(partFlags&0x70)limitIssues.push("partition_processor_configuration_changed");
    }
    if(w>=56)dc=u32(b,o+52);
    if((partFlags&1)&&dc)limitIssues.push("undefined_capacity_flag_with_nonzero_limit");
    if(w>=58){
      groupState=b[o+56]&0x40?"member":"none";
      if(groupState==="member"&&w>=72){group=txt(b,o+60,8,true)||null;groupLimit=u32(b,o+68);}
    }
    if(w>=16&&s[5]){
      const [po,pw,pn]=s[5], n=u16(b,o+10), first=u32(b,o+12);
      if(n&&pw>=16){
        assert(first+n<=pn,"Invalid processor range in the writer partition");
        for(let i=first;i<first+n;i++){
          const e=po+i*pw;
          if(u16(b,e+10)===65535)limitIssues.push("dedicated_processor_seen");
          if(b[e+12]&0x18)limitIssues.push("hard_cap_or_cap_change_seen");
          if(pw>=76&&u32(b,e+72))limitIssues.push("absolute_hardware_cap_seen");
          if(pw>=80&&u32(b,e+76))limitIssues.push("hardware_group_limit_seen");
        }
      }
    }
  }
  const ticks=BigInt.asIntN(64,word(b,p+60));
  const offsetUs=Number(ticks/4096n), validOffset=ticks%4096n===0n&&Math.abs(offsetUs)<DAY*1000;
  const utc=validOffset?start-offsetUs/1000:null;
  const rmfSystem=s[0][1]>=104?txt(b,p+96,8):"";
  return {sid,cpc:cpc||null,lpar:lpar||null,start,duration,utc,rmfSystem,partitionCandidates:parts.length,
    lac:u32(b,c+36),wla:u32(b,c+32),dc,groupState,group,groupLimit,partFlags,
    limitIssues:[...new Set(limitIssues)],skipped:!!(b[p+30]&0x40),
    identity:sid+"/"+b[p+50]+"/"+(s[0][1]>=104?hex(b.subarray(p+88,p+104)):"")};
}
function parse72(b){
  assert(b.length>=68,"Truncated SMF 72-3 sections");
  const s=rmfDirectory(b,5),p=single(s[0],104),c=single(s[1],128);
  assert(!u16(b,p+74),"Application-level split RMF records are unsupported");
  const [start,duration]=rmfTime(b,p), flags=b[c];
  const type=b[c+1]&4?"tenant_report":flags&128?"report":"service",activity=!(flags&64),policyAvailable=!(flags&32);
  const common={sysplex:txt(b,p+88,8),system:txt(b,p+96,8),sid:txt(b,14,4),
    start,duration,type,activity,policyAvailable,policy:txt(b,c+4,8),workload:txt(b,c+80,8),className:txt(b,c+120,8)};
  const [o,w,n]=s[4];
  assert(n&&w>=64,"Missing or truncated class period section");
  return Array.from({length:n},(_,i)=>{
    const a=o+w*i,f=k=>activity&&k+8<=w?hfp(b,a+k):null;
    return {...common,period:b[a+8],importance:policyAvailable?u16(b,a+18):null,tcb:f(32),srb:f(56),ziip:f(544),zaap:f(560)};
  });
}
function parse89(b){
  assert(b.length>=52,"Truncated SMF 89-1 sections");
  const declared=u32(b,24);
  assert(declared>=24&&24+declared<=b.length,"Invalid SMF 89-1 header length");
  const s=[28,36,44].map(p=>triplet(b,p));
  bounds(b,s,Math.max(52,24+declared),[36,24,72]);
  assert(s[0][2]===1&&s[1][2]===1,"Missing product or system section");
  const [[p],[sys],[o,w,n]]=s;
  const common={sid:txt(b,14,4),system:txt(b,sys,8),usageStart:stamp(b,sys+12,sys+8),
    usageEnd:stamp(b,sys+20,sys+16),recordingStart:stamp(b,p+24,p+20),recordingEnd:stamp(b,p+32,p+28)};
  if(!n)return [{...common,evidence:"no_registration",owner:null,name:null,version:null,qualifier:null,productId:null,tcb:null,srb:null,flags:null}];
  return Array.from({length:n},(_,i)=>{
    const a=o+w*i;
    return {...common,evidence:"registered",owner:txt(b,a,16),name:txt(b,a+16,16),version:txt(b,a+32,8),
      qualifier:txt(b,a+40,8),productId:txt(b,a+48,8),tcb:hfp(b,a+56)/100,srb:hfp(b,a+64)/100,
      flags:w>=73?hex(b.subarray(a+72,a+73)):""};
  });
}
function parse30(b){
  assert(b.length>=64,"Truncated SMF 30 section table");
  if(!u16(b,62))return [];
  const s=[32,56].map(p=>triplet(b,p));bounds(b,s,64,[164,44]);
  const i=single(s[0],164),c=single(s[1],44), startTod=word(b,i+148),endTod=word(b,i+156);
  assert(startTod&&endTod>=startTod,"Invalid TOD fields");
  const flags=u16(b,c+2);
  let reader=null;try{reader=stamp(b,i+68,i+64);}catch(e){}
  return [{sid:txt(b,14,4),subtype:u16(b,22),job:txt(b,i,8),jesId:txt(b,i+32,8),
    step:txt(b,i+16,8),stepNumber:u16(b,i+40),start:stamp(b,c+40,c+36),reader,
    startTod:hex(b.subarray(i+148,i+156)),endTod:hex(b.subarray(i+156,i+164)),
    flags:flags.toString(16).padStart(4,"0"),
    cpu:((flags&0xc000)===0xc000)?null:u32(b,c+4)/100,srb:((flags&0xa000)===0xa000)?null:u32(b,c+8)/100}];
}
const recordBytes=parts=>{
  const size=parts.reduce((sum,p)=>sum+p.length,4);
  assert(size<=65535,"Logical SMF record exceeds the length limit");
  const out=new Uint8Array(size);out[0]=size>>8;out[1]=size&255;
  let pos=4; for(const p of parts){out.set(p,pos);pos+=p.length;}
  return out;
};
function *frames(b,format,stats={}){
  const blocked=format==="bdw"; let pos=0, pending=null,total=0; stats.blocks=0;
  while(pos<b.length){
    let end=b.length;
    if(blocked){
      assert(pos+4<=end&&!(b[pos]&128)&&!b[pos+2]&&!b[pos+3],"Invalid or extended BDW");
      const size=u16(b,pos);
      assert(size>=8&&pos+size<=end,"Truncated BDW block");
      end=pos+size;pos+=4;stats.blocks++;
    }
    while(pos<end){
      assert(pos+4<=end&&b[pos+2]<=3&&!b[pos+3],"Invalid RDW/SDW at offset "+pos);
      const size=u16(b,pos),flag=b[pos+2];
      assert(size>=5&&pos+size<=end,"Record or segment exceeds block boundaries at offset "+pos);
      assert(format!=="rdw"||!flag,"Unexpected spanned record in RDW format");
      const item=b.subarray(pos,pos+size); pos+=size;
      if(flag===0||flag===1){
        assert(!pending,"A new record starts before the spanned record ends");
        if(!flag){
          assert(size>=6,"Logical record is shorter than the SMF header");
          total++;yield item;
        }else{pending=[item.subarray(4)];}
      }else{
        assert(pending,"Continuation segment without a first segment");
        pending.push(item.subarray(4));
        assert(pending.reduce((sum,x)=>sum+x.length,4)<=65535,"Logical record exceeds the length limit");
        if(flag===2){total++;yield recordBytes(pending);pending=null;}
      }
    }
  }
  assert(!pending,"Incomplete spanned record");
  assert(total,"No SMF records found");
}
const isZip=b=>b.length>=4&&b[0]===80&&b[1]===75&&((b[2]===3&&b[3]===4)||(b[2]===5&&b[3]===6));
// A conventional BDW resembles an RDW. Reject an ambiguous first block whose
// entire payload also parses as one or more valid segment descriptors.
function looksBlocked(record) {
  if (record.length > 32767 || record.length < 9) return false;
  let pos = 4;
  while (pos < record.length) {
    if (pos + 4 > record.length || record[pos + 2] > 3 || record[pos + 3]) return false;
    const size = u16(record, pos);
    if (size < 5) return false;
    pos += size;
  }
  return pos === record.length;
}

function chooseFormat(b){
  const fits=[];
  for(const format of ["rdw","bdw","sdw"]){
    try{
      let count=0, recognized=0;for(const row of frames(b,format)){
        count++;
        if(row[5]&&row.length>=18)recognized++;
      }
      if(recognized)fits.push({format,count,recognized});
    }catch(e){}
  }
  assert(fits.length,"Unrecognized file format. Choose a binary SMF file with RDW, BDW or SDW headers.");
  fits.sort((a,b)=>b.recognized/b.count-a.recognized/a.count||b.recognized-a.recognized);
  return fits[0].format;
}
// SMF header bit 1 indicates a subtype. Some known layouts omit the flag.
const hasSubtype=record=>Boolean(record[4]&0x40)||[30,70,72,89].includes(record[5]);
function decode(b,format="auto",mapping=null,table=CP037){
  const previous=characters;
  characters=table;
  try { return decodeRecords(b,format,mapping); }
  finally { characters=previous; }
}
function decodeRecords(b,format,mapping){
  assert(b&&b.length<=MAX_BYTES,"File exceeds the 128 MiB limit");
  if(format==="auto")format=chooseFormat(b);
  assert(["rdw","bdw","sdw"].includes(format),"Unsupported format");
  const result={format,records:0,blocks:0,inventory:{},capacity:[],workload:[],products:[],jobs:[],errors:[],errorTypes:{},errorCount:0};
  for(const bRecord of frames(b,format,result)){
    result.records++;
    const type=bRecord[5], subtype=bRecord.length>=24&&hasSubtype(bRecord)?u16(bRecord,22):null;
    const key=String(type)+(subtype===null?"":"-"+subtype);
    result.inventory[key]=(result.inventory[key]||0)+1;
    try{
      if(hasSubtype(bRecord)&&bRecord.length<24)fail("Truncated SMF header");
      const selected=bRecord.length>=24?u16(bRecord,22):null;
      if(type===70&&selected===1)result.capacity.push(parse70(bRecord,mapping));
      if(type===72&&selected===3)for(const row of parse72(bRecord))result.workload.push(row);
      if(type===89&&selected===1)for(const row of parse89(bRecord))result.products.push(row);
      if(type===30&&[2,3].includes(selected))for(const row of parse30(bRecord))result.jobs.push(row);
    }catch(error){
      result.errorCount++; result.errorTypes[type]=(result.errorTypes[type]||0)+1;
      if(result.errors.length<40)result.errors.push({record:result.records,type,key,message:error.message});
    }
  }
  return result;
}
const readMap=text=>{
  const lines=text.replace(/^\uFEFF/,"").split(/\r?\n/).filter(s=>s.trim()), mapping=new Map;
  assert(lines.shift()==="sid,cpc,lpar","Expected CSV header: sid,cpc,lpar");
  for(const line of lines){
    const cells=line.split(",").map(s=>s.trim());
    assert(cells.length===3&&cells.every(Boolean)&&!mapping.has(cells[0]),"Invalid mapping row or duplicate SID");
    mapping.set(cells[0],cells.slice(1));
  }
  assert(mapping.size,"Empty SID mapping");return mapping;
};
function merge(results){
  const a={format:new Set,records:0,blocks:0,inventory:{},capacity:[],workload:[],products:[],jobs:[],errors:[],errorTypes:{},errorCount:0};
  for(const result of results){
    a.format.add(result.format);a.records+=result.records;a.blocks+=result.blocks;a.errorCount+=result.errorCount;
    for(const field of ["inventory","errorTypes"])
      for(const [key,v] of Object.entries(result[field]))a[field][key]=(a[field][key]||0)+v;
    for(const field of ["capacity","workload","products","jobs","errors"])
      for(const v of result[field])a[field].push(v);
  }
  return a;
}
const crcTable=new Uint32Array(256);
for(let i=0;i<256;i++){let x=i;for(let j=0;j<8;j++)x=x&1?0xedb88320^(x>>>1):x>>>1;crcTable[i]=x;}
const crc32=b=>{let n=0xffffffff;for(const x of b)n=crcTable[(n^x)&255]^(n>>>8);return (n^0xffffffff)>>>0;};
async function zipEntries(b,accept){
  const view=new DataView(b.buffer,b.byteOffset,b.byteLength), l16=p=>view.getUint16(p,true),l32=p=>view.getUint32(p,true);
  let end=b.length-22;
  while(end>=Math.max(0,b.length-65557)&&!(l32(end)===0x06054b50&&end+22+l16(end+20)===b.length))end--;
  assert(end>=Math.max(0,b.length-65557),"ZIP directory not found");
  const n=l16(end+10), dirSize=l32(end+12), dir=l32(end+16);
  assert(!l16(end+4)&&!l16(end+6)&&n===l16(end+8)&&n<1024&&dir+dirSize===end,"Unsupported split archive, ZIP64 or invalid ZIP structure");
  const entries=[]; let pos=dir,total=0;
  for(let i=0;i<n;i++){
    assert(pos+46<=end&&l32(pos)===0x02014b50,"Invalid ZIP directory");
    const flags=l16(pos+8),method=l16(pos+10),crc=l32(pos+16),packedSize=l32(pos+20),size=l32(pos+24);
    const length=l16(pos+28), extra=l16(pos+30), comment=l16(pos+32), offset=l32(pos+42);
    assert(pos+46+length+extra+comment<=end,"Truncated ZIP entry name");
    const name=new TextDecoder().decode(b.subarray(pos+46,pos+46+length));
    pos+=46+length+extra+comment;
    if(!accept(name))continue;
    total+=size;
    assert(total<=MAX_BYTES,"Extracted files exceed 128 MiB");
    assert(!(flags&1)&&[0,8].includes(method),"Encrypted ZIP or unsupported compression method");
    assert(offset+30<=dir&&l32(offset)===0x04034b50,"Invalid ZIP header");
    const from=offset+30+l16(offset+26)+l16(offset+28);
    assert(from+packedSize<=dir,"Truncated ZIP entry");
    const compressed=b.subarray(from,from+packedSize);let data=compressed;
    if(method===8){
      assert(typeof DecompressionStream!=="undefined","This browser cannot extract ZIP files. Extract the archive and select the files again.");
      let reader;try{reader=new Blob([compressed]).stream().pipeThrough(new DecompressionStream("deflate-raw")).getReader();}
      catch(e){fail("This browser does not support this ZIP compression method. Extract the archive and select the files again.");}
      data=new Uint8Array(size);let at=0;
      try{
        while(true){const {done,value}=await reader.read();if(done)break;assert(at+value.length<=size,"Extracted ZIP entry exceeds its declared size");data.set(value,at);at+=value.length;}
        assert(at===size,"Incomplete ZIP extraction");
      }finally{reader.cancel().catch(()=>{});}
    }
    assert(data.length===size&&crc32(data)===crc,"ZIP integrity check failed (CRC)");
    entries.push({name,data});
  }
  return entries;
}
async function unzip(b){
  const entries=await zipEntries(b,name=>!name.endsWith("/")&&!name.startsWith("__MACOSX/")&&
    (/\.(rdw|sdw|bdw|smf|bin|dat)$/i.test(name)||!name.includes(".")));
  assert(entries.length,"No SMF files found in the ZIP archive");
  // Bundles sometimes ship physical BDW and logical RDW for one capture.
  // Suppress the companion only when its name and full logical record stream both match.
  const captureKey=name=>name.replace(/(?:\.(?:physical|logical|normalized))?\.(?:bdw|rdw|sdw)$/i,"").toLowerCase();
  const physical=new Map(entries.filter(f=>/\.bdw$/i.test(f.name)).map(f=>[captureKey(f.name),f]));
  const sameLogical=(raw,logical)=>{
    try{
      const expected=frames(raw,"bdw"), actual=frames(logical,"sdw");
      for(;;){
        const a=expected.next(),b=actual.next();
        if(a.done||b.done)return a.done===b.done;
        if(a.value.length!==b.value.length||a.value.some((v,i)=>v!==b.value[i]))return false;
      }
    }catch(e){return false;}
  };
  const files=entries.filter(f=>{
    if(!/\.rdw$/i.test(f.name))return true;
    const counterpart=physical.get(captureKey(f.name));
    return !counterpart||!sameLogical(counterpart.data,f.data);
  });
  return {files,skipped:entries.length-files.length};
}
async function importBytes(b,name){
  assert(b.length<=MAX_BYTES,"File exceeds the 128 MiB limit");
  return isZip(b)?unzip(b):{files:[{name,data:b}],skipped:0};
}
function hourCoverage(samples,invalid=false){
  const samplesByHour=new Map;
  for(const sample of samples){
    if(sample.utc===null)continue;
    const stop=sample.utc+sample.duration;
    for(let h=Math.floor(sample.utc/HOUR)*HOUR;h<stop;h+=HOUR){
      if(!samplesByHour.has(h))samplesByHour.set(h,[]);
      samplesByHour.get(h).push(sample);
    }
  }
  const rows=[];
  for(const [h,items] of [...samplesByHour.entries()].sort((a,b)=>a[0]-b[0])){
    const samples=items.sort((a,b)=>a.utc-b.utc), issues=new Set;
    let cursor=h, covered=0;
    for(const s of samples){
      const start=Math.max(h,s.utc),end=Math.min(h+HOUR,s.utc+s.duration);
      if(s.utc<h||s.utc+s.duration>h+HOUR)issues.add("crossing_hour");
      if(start<cursor)issues.add("overlap");
      if(start>cursor)issues.add("incomplete_hour");
      if(s.skipped)issues.add("rmf_skipped_samples");
      if(s.partFlags&0x80)issues.add("partition_activation_changed");
      covered+=Math.max(0,end-Math.max(start,cursor));cursor=Math.max(cursor,end);
    }
    if(cursor<h+HOUR)issues.add("incomplete_hour");
    if(new Set(samples.map(s=>s.identity)).size>1)issues.add("changing_writer_identity");
    if(samples.some(s=>!s.cpc||!s.lpar))issues.add("writer_identity_missing");
    if(invalid)issues.add("decoder_error");
    const rawComplete=issues.size===0;
    const mean=field=>samples.reduce((sum,s)=>sum+s[field],0)/samples.length;
    const qualifiedRaw=rawComplete?mean("lac"):null, dc=new Set(samples.map(s=>s.dc));
    let candidate=null;
    for(const s of samples)for(const reason of s.limitIssues)issues.add(reason);
    if(dc.has(null))issues.add("writer_defined_capacity_unavailable");
    if([...dc].filter(n=>n!==null).length>1)issues.add("defined_capacity_changed_within_hour");
    if(!issues.size&&dc.has(0)&&samples.some(s=>s.wla===0))issues.add("available_capacity_unavailable");
    if(!issues.size)candidate=Math.min(qualifiedRaw,dc.has(0)?mean("wla"):[...dc][0]);
    rows.push({hour:h,covered,observedLac:mean("lac"),qualifiedRaw,candidate,issues:[...issues],count:samples.length});
  }
  return rows;
}
function groupBy(list,key){
  const result=new Map;
  for(const item of list){const k=key(item);if(!result.has(k))result.set(k,[]);result.get(k).push(item);}
  return result;
}
function positiveWlm(row){return row.type==="service"&&row.activity&&((row.tcb||0)+(row.srb||0)>0);}
function rankWlm(rows){
  return [...groupBy(rows.filter(r=>r.type==="service"&&r.activity),r=>JSON.stringify([r.className,r.workload])).values()]
    .map(list=>({label:list[0].className||"(unnamed)",workload:list[0].workload,rows:list.length,
      total:list.reduce((n,r)=>n+(r.tcb||0)+(r.srb||0),0)})).filter(r=>r.total>0).sort((a,b)=>b.total-a.total);
}
function rankJobs(rows){
  return [...groupBy(rows,r=>JSON.stringify([r.sid,r.job,r.jesId,r.reader])).values()].map(list=>{
    const row=list[0], seen=new Set;let cpu=0,srb=0,missing=0,duplicates=0, overlaps=0;
    const lastEnd=new Map;
    // Aggregate observed intervals only. Exclude repeated or overlapping same-step observations.
    list.sort((a,b)=>a.startTod.localeCompare(b.startTod)||a.endTod.localeCompare(b.endTod));
    for(const item of list){
      const step=JSON.stringify([item.step,item.stepNumber]),key=JSON.stringify([step,item.startTod,item.endTod]);
      if(seen.has(key)){duplicates++;continue;}seen.add(key);
      if(lastEnd.has(step)&&lastEnd.get(step)>item.startTod){overlaps++;continue;}
      lastEnd.set(step,item.endTod);
      if(item.cpu===null||item.srb===null)missing++;
      else {cpu+=item.cpu;srb+=item.srb;}
    }
    return {sid:row.sid,job:row.job,jesId:row.jesId,reader:row.reader,cpu,srb,total:cpu+srb,count:list.length,missing,duplicates,overlaps};
  }).sort((a,b)=>b.total-a.total);
}
// Each raw scan worker runs one request and owns its own decoder.
function selectCharacters(table){
  assert(Array.isArray(table)&&table.length===256,"Invalid EBCDIC table");
  characters=table;
}
const api={selectCharacters,MAX_BYTES,HOUR,looksBlocked,hasSubtype,parse70,parse89,decode,merge,writerSid,readMap,importBytes,zipEntries,frames,hourCoverage,groupBy,rankWlm,rankJobs,positiveWlm,iso};
if(typeof module!=="undefined")module.exports=api;
else root.SMF=Object.freeze(api);
})(globalThis);

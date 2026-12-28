import {pair} from './view.js'
const $=s=>document.querySelector(s)
const icons={
 download:'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
 folder:'M3 6v14h18V7H11L9 4H3v2Z M3 10h18',
 reset:'M3 4v6h6M4 10a8.5 8.5 0 1 1 1 7',
 edges:'m12 2 10 5.5v10L12 23 2 17.5v-10L12 2Zm0 11L2 7.5M12 13l10-5.5M12 13v10',
 dots:'M6 6h12v12H6zM4 4h4v4H4zM16 4h4v4h-4zM4 16h4v4H4zM16 16h4v4h-4z',
 grid:'M3 3h18v18H3zM3 9h18M3 15h18M9 3v18M15 3v18',
 linked:'M10 13a5 5 0 0 0 7 .1l3-3a5 5 0 0 0-7-7l-1.6 1.6M14 11a5 5 0 0 0-7-.1l-3 3a5 5 0 0 0 7 7l1.6-1.6',
 expand:'M3 9V3h6m6 0h6v6M3 15v6h6m6 0h6v-6',
 shrink:'M9 3v6H3m12-6v6h6M3 15h6v6m6 0v-6h6',
 warn:'M12 3 1 21h22ZM12 9v5m0 3v.2'
}
const icon=(k,size=16)=>'<svg aria-hidden="true" width="'+size+'" height="'+size+'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="'+icons[k]+'"/></svg>'
function el(tag,parent,cls='',content=''){
 const node=document.createElement(tag)
 node.className=cls;node.textContent=content;parent.append(node)
 return node
}
function button(parent,k,title,fn,show=false){
 const b=el('button',parent);b.title=title;b.setAttribute('aria-label',title)
 b.innerHTML=icon(k);if(show)el('span',b,'',title)
 b.onclick=fn;return b
}
const options={edges:true,dots:true,grid:true,linked:true,warn:false,squares:false}
let stages,recipe,shown='',busy=false,pending=false,views=[],focused=null,runId='',version=''
const status=$('#status')
function updateStatus(msg){
 status.textContent=msg||(busy?'Processing…':shown!==JSON.stringify(recipe)?'Changes pending':'Blender '+version)
 status.classList.toggle('busy',busy||!!msg||shown!==JSON.stringify(recipe))
 const stale=busy||shown!==JSON.stringify(recipe)||!runId
 document.querySelectorAll('a').forEach(a=>{
   a.classList.toggle('disabled',stale)
   if(stale)a.removeAttribute('href')
   else a.href=a.dataset.url
 })
 $('#run').disabled=busy||shown===JSON.stringify(recipe)
}
function refresh(){
 for(const v of views)if(v)v.refresh()
}
for(const [k,name] of Object.entries({edges:'Edges',dots:'Vertices',grid:'Grid',linked:'Link views',warn:'Issues'})){
 const b=button($('#tools'),k,name,()=>{
  options[k]=!options[k]
  if(k==='warn')$('main').classList.toggle('issues',options.warn)
  b.classList.toggle('on',options[k]);b.setAttribute('aria-pressed',options[k])
  if(k==='linked'&&options.linked)for(const v of views)if(v)v.states[1]={...v.states[0]}
  refresh()
 },true)
 b.classList.toggle('on',options[k]);b.setAttribute('aria-pressed',options[k])
}
function focus(index){
 focused=index===focused?null:index
 $('main').classList.toggle('focus',focused!==null)
 document.querySelectorAll('.card').forEach((c,i)=>{
  c.classList.toggle('expanded',i===focused)
  const b=c.querySelector('button.expand')
  if(b){b.innerHTML=icon(i===focused?'shrink':'expand');b.title=i===focused?'Show all':'Expand'}
 })
 refresh()
}
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&focused!==null)focus(null)})
let compareTouchup=true
function display(data){
 if(!recipe.some(s=>s.enabled&&s.stage==='Torus touchup'))options.squares=false
 const rendered=JSON.stringify(recipe)
 const old=views;views=[];old.forEach(v=>v?.dispose())
 $('#cards').replaceChildren()
 $('#count').textContent=data.models.length+(data.models.length===1?' model':' models')
 let successes=0
 data.models.forEach((model,i)=>{
  const compare=model.prior&&compareTouchup
  const m=compare?{...model,before:model.prior}:model
  const card=el('article',$('#cards'),'card')
  const top=el('div',card,'cardTitle')
  top.innerHTML=icon('edges',17)
  const name=el('span',top,'',m.name);el('span',name,'ext','.blend')
  el('div',top,'spacer')
  if(m.error){el('div',card,'pending',m.error);return}
  successes++
  if(m.counts?.at(-1)){
   const badge=el('span',top,'routes',m.counts.at(-1)+' islands')
   badge.title=recipe.flatMap((s,j)=>s.enabled&&s.scope!=='all'?
    [(j+1)+' '+s.stage+' ('+s.scope+') — '+m.counts[j]+' / '+m.counts.at(-1)]:[]).join('\n')
  }
  if(m.warnings.length){
   const w=el('span',top,'warning')
   w.innerHTML=icon('warn',14)
   el('span',w,'',m.after.stats.warped?m.after.stats.warped+' non-planar':'Review')
   w.title=m.warnings.join('\n')
  }
  button(top,'reset','Reset view',()=>views[i].reset())
  button(top,'expand','Expand',()=>focus(i)).className='expand'
  const a=el('a',top)
  a.dataset.url='/download/'+data.run+'/'+i+'.blend';a.download=m.name+'-planar.blend'
  a.innerHTML=icon('download');a.title='Download this preview as .blend';a.setAttribute('aria-label',a.title)
  if(recipe.some(s=>s.enabled&&s.stage==='Torus touchup')){
   const row=el('div',card,'touchReport')
   const changes=Object.entries(m.touchup||{}).map(([op,n])=>n+' '+(op==='rotate'?'rotation':op)+(n===1?'':'s'))
   el('span',row,'', (m.prior?'Final touchup':'Touchup')+' · '+(changes.join(' · ')||'No edits applied'))
   if(m.prior){
    const swap=el('button',row,'',compare?'Compare source':'Compare touchup')
    swap.onclick=()=>{
     if(rendered!==JSON.stringify(recipe))return
     compareTouchup=!compareTouchup
     const scroll=$('main').scrollTop
     display(data);updateStatus();$('main').scrollTop=scroll
    }
   }
  }
  const panes=el('div',card,'panes')
  const canvases=['before','after'].map(k=>{
   const box=el('div',panes,'pane '+k)
   const c=el('canvas',box);c.setAttribute('aria-label',m.name+' '+k)
   el('span',box,'tag',k==='before'?(compare?'Before touchup':'Source'):(compare?'After touchup':'After'))
   const issues=el('div',box,'diagnostics')
   for(const [key,label] of Object.entries({invalid:'Invalid',overlap:'Overlap',sliver:'Sliver',warp:'Warp',contact:'Piece contact'})){
    const count=Object.values(m[k].issues.flags).filter(x=>x===key).length
    if(count)el('span',issues,key,label+' '+count)
   }
   const {edges,verts}=m[k].issues
   if(edges.length||verts.length)el('span',issues,'invalid',edges.length+' edges · '+verts.length+' verts')
   if(!issues.children.length)issues.textContent='No issues detected'
   const bar=el('div',box,'metric'), stats=m[k].stats
   for(const [key,label] of Object.entries({vertices:'Verts',faces:'Faces',ngons:'N-gons',coverage:'Area',normals:'Normals'})){
    const field=el('span',bar,'',label)
    if(key==='coverage')field.title='Surface area in polygons with 5 or more vertices'
    el('strong',field,'',stats[key].toLocaleString()+(key==='coverage'?'%':''))
   }
   if(recipe.some(s=>s.enabled&&(s.mix||s.stage==='Torus touchup'))&&stats.faces){
    const mix=el('div',box,'composition')
    for(const [key,label] of Object.entries({ngons:'N-gons',tris:'Tris',quads:'Quads'})){
     const part=el('span',mix,key,label+' '+(100*stats[key]/stats.faces).toFixed(1)+'%')
     part.title=stats[key]+' of '+stats.faces+' faces'
    }
   }
   if(recipe.some(s=>s.enabled&&s.stage==='Torus touchup')){
    const p=stats.profile, row=el('div',box,'composition')
    for(const [label,value,hint] of [
     ['Square junctions',p.square,'Four edges with all four corners within 25° of a right angle'],
     ['Largest quad group',p.largestGroup,'Quads connected by shared edges, including turns'],
     ['Crowded quads',p.crowded,'Quads sharing edges with three or four other quads'],
     ['Quad runs',p.runs+(p.runs?' · max '+p.longest:''),'Strips of 3+ quads continuing across opposite edges'],
     ['Concave 6+',p.concave+'/'+p.large,'Faces with 6+ sides and an inward turn over 10° · reference 20/27'],
     ['Tri neighbors',Math.round(100*p.bridges)+'%','Triangles bordering an n-gon · reference 89%'],
     ['Largest patch',p.patch,'Edge-connected triangles · reference 12'],
     ['3–4 edges',Math.round(100*p.simple)+'%','Vertices with three or four edges · reference 73%']]){
     if(label==='Square junctions'){
      const b=el('button',row,'squareToggle',label+' '+value)
      b.title=hint+' · Click to highlight both views'
      b.setAttribute('aria-pressed',String(options.squares))
      b.onclick=()=>{
       options.squares=!options.squares
       document.querySelectorAll('.squareToggle').forEach(control=>control.setAttribute('aria-pressed',String(options.squares)))
       refresh()
      }
     }else el('span',row,'',label+' '+value).title=hint
    }
   }
   return c
  })
  views[i]=pair(canvases,m,options,old[i]?.states)
 })
 if(focused!==null){const i=focused;focused=null;focus(i)}
 runId=successes?data.run:''
 $('#export').dataset.url='/download/'+runId+'/models.zip'
}
async function preview(){
 if(busy){pending=true;return}
 const requested=JSON.stringify(recipe)
 if(requested===shown){updateStatus();return}
 busy=true;updateStatus()
 let error=''
 try{
  const response=await fetch('/preview',{method:'POST',headers:{'Content-Type':'application/json'},body:requested})
  const data=await response.json()
  if(!response.ok)throw new Error(data.error)
  if(requested===JSON.stringify(recipe)){
   version=data.version;display(data);shown=requested
  }
 }catch(e){
  error=e.message
  if(!shown)$('#cards').textContent=error
 }finally{
  busy=false;updateStatus(error)
  if(pending){pending=false;preview()}
 }
}
function changed(){
 updateStatus()
 if($('#live').checked)preview()
}
function entry([stage,enabled,fields]){
 return {stage,enabled,scope:'all',tolerance:6,share:80,...Object.fromEntries(fields.map(([key,,value])=>[key,value]))}
}
function defaults(){
 const steps=stages.map(entry)
 const cleanup=steps.splice(steps.findIndex(s=>s.stage==='Clean geometry'),1)[0]
 steps.splice(steps.findIndex(x=>x.stage==='Decimate')+1,0,{...cleanup})
 steps.splice(steps.findIndex(x=>x.stage==='Make planar')+1,0,cleanup)
 const dissolve=steps.find(x=>x.stage==='Limited dissolve')
 steps.splice(steps.findIndex(x=>x.stage==='Make planar')+1,0,{...dissolve,angle:0.1})
 return steps
}
function revise(index){
 build()
 $('#stages').children[index]?.scrollIntoView({block:'nearest'})
 changed()
}
function move(from,to){
 if(from===to)return
 recipe.splice(to,0,recipe.splice(from,1)[0])
 revise(to)
}
let dragging=null
function build(){
 $('#stages').replaceChildren()
 $('#add').disabled=recipe.length>=24
 recipe.forEach((item,i)=>{
  const {stage:name,enabled}=item
  const fields=stages.find(s=>s[0]===name)[2]
  const group=el('section',$('#stages'),'stage'+(enabled?'':' off'))
  const title=el('div',group,'stageTitle')
  const grip=el('span',title,'step',String(i+1).padStart(2,'0'))
  grip.draggable=true
  grip.title='Drag to reorder'
  grip.ondragstart=e=>{dragging=i;e.dataTransfer.setData('text/plain',String(i))}
  grip.ondragend=()=>{dragging=null}
  group.ondragover=e=>{
   if(dragging===null)return
   e.preventDefault()
   group.dataset.drop=dragging<i?'below':dragging>i?'above':''
  }
  group.ondragleave=e=>{if(!group.contains(e.relatedTarget))delete group.dataset.drop}
  group.ondrop=e=>{
   if(dragging===null)return
   e.preventDefault()
   move(dragging,i);dragging=null
  }
  const label=el('label',title,'',name)
  const toggle=el('input',label);toggle.type='checkbox';toggle.checked=enabled
  toggle.onchange=()=>{
    item.enabled=toggle.checked
    group.classList.toggle('off',!toggle.checked);changed()
  }
  const actions=el('div',title,'actions')
  function action(symbol,description,fn,disabled=false){
   const b=el('button',actions,'',symbol)
   b.title=description+' '+name;b.setAttribute('aria-label',b.title)
   b.onclick=fn;b.disabled=disabled
  }
  action('↑','Move up',()=>move(i,i-1),i===0)
  action('↓','Move down',()=>move(i,i+1),i===recipe.length-1)
  action('⧉','Duplicate',()=>{recipe.splice(i+1,0,{...item});revise(i+1)},recipe.length>=24)
  action('×','Remove',()=>{recipe.splice(i,1);revise(i)})
  const body=el('div',group,'fields')
  if(name==='Torus touchup')el('p',body,'reference','Reference · 20 of 27 large faces have inward turns over 10°. 55% n-gon area, 89% of triangles bordering n-gons. Movement is relative to median edge length.')
  const target=el('label',body,'field target','Apply to')
  const scope=el('select',target)
  for(const [key,title] of Object.entries({all:'All islands',boxy:'Boxy',other:'Other'}))scope.add(new Option(title,key))
  scope.value=item.scope
  scope.onchange=()=>{item.scope=scope.value;revise(i)}
  const filters=item.scope==='all'?[]:[
   ['tolerance','Near 0° or 90°',6,0,30,1,'°'],
   ['share','Boxy if at least',80,0,100,1,'%']]
  const ratios=['ngons','tris','quads']
  const controls={}
  for(const [key,text,,min,max,step,unit] of [...filters,...fields]){
   if(ratios.includes(key)&&!item.mix)continue
   const field=el('label',body,'field',text)
   if(key==='repair'||key==='mix'){
    const check=el('input',field);check.type='checkbox';check.checked=!!item[key]
    check.onchange=()=>{item[key]=Number(check.checked);revise(i)}
    continue
   }
   const box=el('span',field,'value'), num=el('input',box)
   num.type='number';box.append(unit)
   const slider=el('input',body);slider.type='range'
   for(const input of [num,slider]){
    Object.assign(input,{min,max,step,value:item[key]});input.setAttribute('aria-label',name+' '+text+(input===num?' value':''))
   }
   function paint(){
    slider.value=num.value=item[key]
    slider.style.setProperty('--fill',100*(item[key]-min)/(max-min)+'%')
   }
   controls[key]=paint
   function sync(){
    num.value=slider.value
    item[key]=+slider.value
    if(ratios.includes(key)){
     const [a,b]=ratios.filter(k=>k!==key)
     const rest=100-item[key], total=item[a]+item[b]
     item[a]=Math.round(rest*(total?item[a]/total:.5))
     item[b]=rest-item[a]
     controls[a]();controls[b]()
    }
    paint()
    updateStatus()
   }
   slider.oninput=sync
   slider.onchange=changed
   num.onchange=()=>{if(num.value!=='')slider.value=num.value;sync();changed()}
   num.onkeydown=e=>{if(e.key==='Enter')num.blur()}
   paint()
  }
 })
}
$('#reset').innerHTML=icon('reset',14)+'Reset'
$('#reset').onclick=()=>{recipe=defaults();$('#name').value='';notice('');build();changed()}
$('#run').onclick=preview
$('#live').onchange=changed
$('#export').innerHTML=icon('download')+'Export all'
$('#export').download='planar-models.zip'
const init=await (await fetch('/recipe')).json()
stages=init.stages
recipe=defaults()
for(const [name] of stages)$('#add').add(new Option(name,name))
$('#add').onchange=e=>{
 const stage=stages.find(s=>s[0]===e.target.value)
 if(!stage)return
 recipe.push({...entry(stage),enabled:true})
 e.target.value=''
 revise(recipe.length-1)
}
$('#folder').innerHTML=icon('folder',17)
$('#folder').append(init.folder)
build()
preview()


const prefix='planar-lab.recipe.'
const saved=$('#saved'), title=$('#name'), file=$('#file')
function notice(text){$('#notice').textContent=text}
function listSaved(){
 saved.replaceChildren(new Option('Load local recipe…',''))
 try{
  for(const key of Object.keys(localStorage).filter(k=>k.startsWith(prefix)).sort()){
   const name=key.slice(prefix.length)
   saved.add(new Option(name,name))
  }
 }catch{notice('Browser storage unavailable. Use JSON files.')}
}
function parseRecipe(text){
 let data=JSON.parse(text)
 // Accept the first fixed-order exports as well as ordered step arrays.
 if(!Array.isArray(data)&&Array.isArray(data?.enabled)&&data.enabled.length===7){
  const old=data
  data=stages.slice(0,7).map(([stage,,fields],i)=>({
   stage,enabled:old.enabled[i],...Object.fromEntries(fields.map(([k])=>[k,old[k]]))
  }))
 }
 if(!Array.isArray(data)||data.length>24)throw Error('Expected up to 24 steps')
 return data.map((raw,i)=>{
  const def=stages.find(([name])=>name===raw?.stage)
  const fail=()=>{throw Error('Invalid step '+(i+1))}
  if(!def||typeof raw.enabled!=='boolean')fail()
  const step=entry(def)
  step.enabled=raw.enabled
  if('scope' in raw){
   if(!['all','boxy','other'].includes(raw.scope))fail()
   step.scope=raw.scope
  }
  const filters='scope' in raw?[['share','',80,0,100,1],['tolerance','',6,0,30,1]]:[]
  for(const [key,,,min,max,increment] of [...def[2],...filters]){
   if(['strips','square','groups'].includes(key)&&raw[key]===undefined){step[key]=0;continue}
   if(def[0]==='Make planar'&&raw.mix===undefined&&key!=='iterations')continue
   const v=raw[key]
   if(!Number.isFinite(v)||v<min||v>max||Math.abs(v/increment-Math.round(v/increment))>1e-6)fail()
   step[key]=v
  }
  if(step.mix!==undefined&&step.ngons+step.tris+step.quads!==100)fail()
  return step
 })
}
function restore(text,name){
 const parsed=parseRecipe(text)
 recipe=parsed
 title.value=name.slice(0,80)
 build();changed();notice('Loaded '+name)
}
saved.onchange=()=>{
 const name=saved.value
 if(!name)return
 try{restore(localStorage.getItem(prefix+name),name)}
 catch(e){notice(e.message)}
 saved.value=''
}
$('#save').onclick=()=>{
 const name=title.value.trim()
 if(!name){notice('Enter a recipe name');title.focus();return}
 try{
  const key=prefix+name
  if(localStorage.getItem(key)!==null&&!confirm('Replace local recipe “'+name+'”?'))return
  localStorage.setItem(key,JSON.stringify(recipe))
  listSaved();notice('Saved locally · '+name)
 }catch{notice('Local save failed. Try Save JSON.')}
}
$('#download').onclick=()=>{
 const link=document.createElement('a')
 link.href=URL.createObjectURL(new Blob([JSON.stringify(recipe,null,2)],{type:'application/json'}))
 link.download=(title.value.trim()||'recipe')+'.json'
 link.click()
 setTimeout(()=>URL.revokeObjectURL(link.href),30000)
}
$('#load').onclick=()=>file.click()
file.onchange=async()=>{
 const source=file.files[0]
 if(!source)return
 try{
  if(source.size>65536)throw Error('Recipe exceeds 64 KB')
  restore(await source.text(),source.name.replace(/\.json$/i,''))
 }catch(e){notice('Load failed · '+e.message)}
 finally{file.value=''}
}
listSaved()

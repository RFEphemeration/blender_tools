// Orthographic, flat-shaded rasterizer. Draw the original polygon edges only,
// with a depth buffer from Blender's tessellation. No WebGL or CDN required.
export function camera(model) {
  const bounds = [0,1,2].map(i => {
    let a=Infinity,b=-Infinity
    for (const p of model.points) { a=Math.min(a,p[i]); b=Math.max(b,p[i]) }
    return [(a+b)/2,b-a]
  })
  const width = Math.max(bounds[0][1],bounds[1][1])
  return { center:bounds.map(b=>b[0]), yaw:.39, pitch:bounds[2][1]>.56*width ? .23 : .75,
           zoom:1, x:0,y:0, width:width||1 }
}

function projection(cam) {
  const a=Math.cos(cam.yaw), b=Math.sin(cam.yaw), c=Math.cos(cam.pitch), d=Math.sin(cam.pitch)
  return ([x,y,z]) => [a*x+b*y, d*(b*x-a*y)-c*z, c*(b*x-a*y)+d*z]
}

function draw(canvas, mesh, state, scale, options, active) {
  const project = projection(state)
  const ratio = active ? 1 : 2
  const w = canvas.width = Math.round(canvas.clientWidth*ratio)
  const h = canvas.height = Math.round(canvas.clientHeight*ratio)
  if (!w || !h) return
  const ctx=canvas.getContext('2d',{willReadFrequently:true})
  const unit=scale*ratio*state.zoom
  const cx=w/2+state.x*ratio, cy=h/2+state.y*ratio
  const points=mesh.points.map(p=>{
    const [x,y,z]=project(p.map((v,i)=>v-state.center[i]))
    return [cx+x*unit,cy+y*unit,z*unit]
  })
  const bg=ctx.createLinearGradient(0,0,0,h)
  bg.addColorStop(0,'#35393f');bg.addColorStop(1,'#292d32')
  ctx.fillStyle=bg;ctx.fillRect(0,0,w,h)
  if(options.grid) {
    ctx.lineWidth=ratio*.65
    const spacing=state.width/10, extent=spacing*45
    for(let axis=0;axis<2;axis++) for(let j=-45;j<=45;j++) {
      ctx.strokeStyle=j?'#ffffff10':axis?'#75ba894d':'#e972724a'
      ctx.beginPath()
      for(const k of [-extent,extent]){
        const [x,y]=project(axis?[spacing*j,k,0]:[k,spacing*j,0])
        ctx.lineTo(cx+x*unit,cy+y*unit)
      }
      ctx.stroke()
    }
  }
  const image=ctx.getImageData(0,0,w,h), rgba=image.data
  const depth=new Float32Array(w*h).fill(-Infinity)
  const palette={invalid:[255,65,68],overlap:[220,88,255],sliver:[255,186,32],warp:[55,177,235],contact:[105,182,163]}
  for(const [t,tri] of mesh.triangles.entries()) {
    const tint=options.warn && palette[mesh.issues.colors[t]]
    const [a,b,c]=tri.map(i=>points[i])
    const x1=b[0]-a[0], y1=b[1]-a[1], z1=b[2]-a[2]
    const x2=c[0]-a[0], y2=c[1]-a[1], z2=c[2]-a[2]
    const det=x1*y2-y1*x2
    if(Math.abs(det)<1e-7) continue
    const nx=y1*z2-z1*y2, ny=z1*x2-x1*z2
    const length=Math.sqrt(nx*nx+ny*ny+det*det)
    const light=(-.38*nx-.72*ny+.58*det)*Math.sign(det)/length
    const shade=94+90*Math.max(0,light)+32*Math.abs(det)/length+15*light
    const color=tint?tint.map(c=>c*(.6+shade/450)):[shade,shade+3,shade+7]
    const left=Math.max(0,Math.ceil(Math.min(a[0],b[0],c[0])))
    const right=Math.min(w-1,Math.floor(Math.max(a[0],b[0],c[0])))
    const top=Math.max(0,Math.ceil(Math.min(a[1],b[1],c[1])))
    const bottom=Math.min(h-1,Math.floor(Math.max(a[1],b[1],c[1])))
    for(let y=top;y<=bottom;y++) for(let x=left;x<=right;x++){
      const u=((x-a[0])*y2-(y-a[1])*x2)/det
      const v=((y-a[1])*x1-(x-a[0])*y1)/det
      if(u<0||v<0||u+v>1)continue
      const z=a[2]+u*z1+v*z2, i=y*w+x
      if(depth[i]>=z)continue
      depth[i]=z
      rgba[4*i]=color[0];rgba[4*i+1]=color[1];rgba[4*i+2]=color[2]
    }
  }
  ctx.putImageData(image,0,0)
  const visible=(x,y,z)=>{
    const i=Math.round(y)*w+Math.round(x)
    return x>=0 && x<w && y>=0 && y<h && (depth[i]<=z+ratio*.8 ||
      depth[i-1]<=z || depth[i+1]<=z || depth[i-w]<=z || depth[i+w]<=z)
  }
  for(const marked of [false,true]){
    if(marked?!options.warn:!options.edges)continue
    ctx.lineWidth=ratio*.83;ctx.strokeStyle='#111418ea';ctx.beginPath()
    if(marked){ctx.strokeStyle='#ff5055';ctx.lineWidth=ratio*2}
    for(const [i,j] of marked?mesh.issues.edges:mesh.edges) {
      const a=points[i], b=points[j], dx=b[0]-a[0], dy=b[1]-a[1]
      const n=Math.max(1,Math.ceil(Math.max(Math.abs(dx),Math.abs(dy))/ratio))
      let start=-1
      for(let k=0;k<=n;k++) {
        const t=k/n, x=a[0]+dx*t,y=a[1]+dy*t
        const show=visible(x,y,a[2]+(b[2]-a[2])*t)
        if(show && start<0) start=t
        if(start>=0 && (!show || k===n)){
          ctx.moveTo(a[0]+dx*start,a[1]+dy*start);ctx.lineTo(x,y);start=-1
        }
      }
    }
    ctx.stroke()
  }
  if(options.warn){
    ctx.fillStyle='#ff5055'
    for(const i of mesh.issues.verts){
      const [x,y,z]=points[i]
      if(visible(x,y,z))ctx.fillRect(x-3*ratio,y-3*ratio,6*ratio,6*ratio)
    }
  }
  if(options.squares){
    ctx.strokeStyle='#ffab29';ctx.lineWidth=2*ratio
    for(const i of mesh.issues.squares){
      const [x,y,z]=points[i]
      if(visible(x,y,z))ctx.strokeRect(x-4*ratio,y-4*ratio,8*ratio,8*ratio)
    }
  }
  if(options.dots){
    ctx.fillStyle='#090b0d';ctx.beginPath()
    for(const [x,y,z] of points) if(visible(x,y,z)){
      ctx.moveTo(x+1.65*ratio,y);ctx.arc(x,y,1.65*ratio,0,Math.PI*2)
    }
    ctx.fill()
  }
  ctx.save();ctx.scale(ratio,ratio);ctx.translate(w/ratio-38,40)
  const axes=[[1,0,0],[0,1,0],[0,0,1]].map((p,i)=>[...project(p),['#ff727d','#95da75','#70adff'][i],'XYZ'[i]])
  ctx.font='bold 9px system-ui';ctx.textAlign='center';ctx.textBaseline='middle'
  for(const [x,y,,color,label] of axes.sort((a,b)=>a[2]-b[2])){
    ctx.strokeStyle=ctx.fillStyle=color;ctx.lineWidth=1.6
    ctx.beginPath();ctx.moveTo(0,0);ctx.lineTo(x*20,y*20);ctx.stroke()
    ctx.beginPath();ctx.arc(x*20,y*20,6,0,Math.PI*2);ctx.fill()
    ctx.fillStyle='#191b20';ctx.fillText(label,x*20,y*20)
  }
  ctx.restore()
}

export function pair(canvases, model, options, old) {
  const base=camera(model.before)
  const states=old||[base,{...base}]
  const meshes=[model.before,model.after]
  let frame,drag=false
  function refresh(){
    cancelAnimationFrame(frame)
    frame=requestAnimationFrame(()=>{
      const projection0=projection(base)
      let x=0,y=0
      for(const p of meshes[0].points) {
        const [u,v]=projection0(p.map((q,i)=>q-base.center[i]))
        x=Math.max(x,Math.abs(u));y=Math.max(y,Math.abs(v))
      }
      const scale=Math.min(canvases[0].clientWidth*.405/x,canvases[0].clientHeight*.413/y)
      canvases.forEach((el,i)=>draw(el,meshes[i],states[i],scale,options,drag))
    })
  }
  function reset(){states[0]={...base};states[1]={...base};refresh()}
  const observer=new ResizeObserver(refresh)
  canvases.forEach((el,i)=>{
    observer.observe(el)
    function update(){
      if(options.linked)states[1-i]={...states[i]}
      refresh()
    }
    el.onpointerdown=e=>{
      if(e.button>1)return
      e.preventDefault();el.setPointerCapture(e.pointerId);drag=true
      let x=e.clientX,y=e.clientY
      el.onpointermove=t=>{
        const s=states[i], dx=t.clientX-x,dy=t.clientY-y
        if(t.shiftKey||e.button===1){s.x+=dx;s.y+=dy}
        else{s.yaw-=dx*.009;s.pitch=Math.max(-1.57,Math.min(1.57,s.pitch+dy*.009))}
        x=t.clientX;y=t.clientY;update()
      }
    }
    el.onlostpointercapture=()=>{el.onpointermove=null;drag=false;refresh()}
    el.onwheel=e=>{e.preventDefault();states[i].zoom=Math.min(8,Math.max(.3,states[i].zoom*Math.exp(-e.deltaY*.0015)));update()}
    el.ondblclick=reset
  })
  return {states,reset,refresh,dispose(){observer.disconnect();cancelAnimationFrame(frame)}}
}

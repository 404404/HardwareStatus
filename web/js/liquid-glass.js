import {fragment as archisvazeFragment} from '../vendor/archisvaze/shaders.js';

// A single viewport surface draws the A2 material behind the Dashboard HTML.
if (!document.documentElement.classList.contains('orbit-embedded')) {
  const root=document.documentElement;
  const images=new Map();
  const renderScale=()=>Math.min(devicePixelRatio||1,1.5,4096/Math.max(1,innerWidth),2160/Math.max(1,innerHeight));
  function loadImage(url){
    if(!images.has(url)){
      if(images.size>=4)images.delete(images.keys().next().value);
      images.set(url,new Promise((resolve,reject)=>{const image=new Image();image.onload=()=>resolve(image);image.onerror=()=>reject(Error('image'));image.src=url;}));
    }
    return images.get(url);
  }
  function split(value){
    let depth=0,quote='',part='',out=[];
    for(const c of value||''){
      if(quote){part+=c;if(c===quote)quote='';continue;}
      if(c==='"'||c==="'"){quote=c;part+=c;continue;}
      if(c==='(')depth++;if(c===')')depth--;
      if(c===','&&depth===0){out.push(part.trim());part='';}else part+=c;
    }
    if(part.trim())out.push(part.trim());return out;
  }
  function position(v,space){
    if(v==='center')return space/2;if(v==='right'||v==='bottom')return space;
    if(v==='left'||v==='top')return 0;
    if(v?.endsWith('%'))return space*parseFloat(v)/100;
    return Number.parseFloat(v)||0;
  }
  async function backdrop(){
    const s=getComputedStyle(document.body), box=document.body.getBoundingClientRect();
    const fixed=split(s.backgroundAttachment)[0]==='fixed';
    const ref=fixed?{x:0,y:0,w:innerWidth,h:innerHeight}:{x:box.left,y:box.top,w:box.width,h:box.height};
    const parts=split(s.backgroundImage), sizes=split(s.backgroundSize), positions=split(s.backgroundPosition);
    const layers=await Promise.all(parts.map(async(css,i)=>{
      const m=css.match(/^url\(["']?(.*?)["']?\)$/), size=sizes[i]||sizes[0]||'auto';
      let im=null,w=ref.w,h=ref.h;
      if(m){
        im=await loadImage(m[1]);
        if(size==='cover'||size==='contain'){
          const scale=(size==='cover'?Math.max:Math.min)(ref.w/im.naturalWidth,ref.h/im.naturalHeight);
          w=im.naturalWidth*scale;h=im.naturalHeight*scale;
        }else if(size==='auto'){w=im.naturalWidth;h=im.naturalHeight;}
        else if(size.includes('%')){
          const a=size.split(/\s+/);w=a[0].endsWith('%')?ref.w*parseFloat(a[0])/100:im.naturalWidth;
          h=a[1]?.endsWith('%')?ref.h*parseFloat(a[1])/100:w*im.naturalHeight/im.naturalWidth;
        }
      }
      const p=(positions[i]||positions[0]||'0% 0%').split(/\s+/);
      return {css,im,w,h,x:ref.x+position(p[0],ref.w-w),y:ref.y+position(p[1]||'50%',ref.h-h)};
    }));
    return {layers,ref,color:s.backgroundColor,css:s.backgroundImage};
  }
  function stops(css){
    const re=/(rgba?\([^)]+\)|#[\da-f]{3,8}|transparent)(?:\s+([\d.]+)%)?/gi;
    const out=[];let m;while((m=re.exec(css)))out.push([m[1]==='transparent'?'rgba(0,0,0,0)':m[1],m[2]?Number(m[2])/100:null]);
    return out.map(([c,p],i)=>[c,p??(out.length===1?0:i/(out.length-1))]);
  }
  function gradient(ctx,l){
    const {x,y,w,h,css}=l, colors=stops(css);if(!colors.length)return;
    ctx.save();let g;
    if(css.startsWith('radial-gradient')){
      const m=css.match(/at\s+([\d.]+)%\s+([\d.]+)%/),cx=m?Number(m[1])/100:.5,cy=m?Number(m[2])/100:.5;
      const rx=Math.max(w*cx,w*(1-cx))*Math.SQRT2,ry=Math.max(h*cy,h*(1-cy))*Math.SQRT2;
      ctx.translate(x+w*cx,y+h*cy);ctx.scale(rx,ry);g=ctx.createRadialGradient(0,0,0,0,0,1);
      for(const [c,p] of colors)g.addColorStop(Math.min(1,Math.max(0,p)),c);
      ctx.fillStyle=g;ctx.fillRect(-2,-2,4,4);
    }else if(css.startsWith('linear-gradient')){
      const m=css.match(/linear-gradient\(([-\d.]+)deg/),a=m?Number(m[1])*Math.PI/180:Math.PI;
      const dx=Math.sin(a),dy=-Math.cos(a),len=Math.abs(w*dx)+Math.abs(h*dy),cx=x+w/2,cy=y+h/2;
      g=ctx.createLinearGradient(cx-dx*len/2,cy-dy*len/2,cx+dx*len/2,cy+dy*len/2);
      for(const [c,p] of colors)g.addColorStop(Math.min(1,Math.max(0,p)),c);
      ctx.fillStyle=g;ctx.fillRect(x,y,w,h);
    }
    ctx.restore();
  }

  const parameters=Object.freeze({blur:4,refraction:1,thickness:12,edge:0.45,transparency:0.92,dispersion:0,shadow:0.35});
  const preferences=['(prefers-reduced-transparency: reduce)','(prefers-contrast: more)',
    '(prefers-reduced-motion: reduce)','(forced-colors: active)','(update: slow)'].map(q=>matchMedia(q));
  let canvas=null, gl=null, program=null, buffer=null, sharp=null, soft=null, uniforms=null;
  let frame=0, sourceKey='', sourceVersion=0, ready=false, failed='', failureKey='', software=false, softwareKnown=false, preblur=false;
  let state='classic', reason='initial', observer;
  const vertexSource='attribute vec2 a; varying vec2 vUv; void main(){vUv=a*.5+.5;gl_Position=vec4(a,0.,1.);}';
  // The upstream A2 surface equations are retained. The viewport texture is
  // already covered and blurred once, so each card samples it without 16 taps.
  const shaderSource=archisvazeFragment
    .replace('uniform sampler2D uBgTex;',`uniform sampler2D uBgTex;
      uniform sampler2D uSoftTex; uniform float uPreblur; uniform vec4 uTopology; uniform vec3 uTopoBg;
      uniform vec3 uTopoDot; uniform float uBackdropPass; uniform float uShadowPass;`)
    .replace('vec3 sampleBg(vec2 screenUV) {',`vec3 topologySurface(vec3 bg, vec2 uv, float soft) {
      vec2 p=uv*uResolution-uTopology.xy;
      if(uTopology.z>0.0 && p.x>=0.0 && p.y>=0.0 && p.x<uTopology.z && p.y<uTopology.w){
        vec2 d=mod(p,20.0)-10.0;
        float dotMask=1.0-smoothstep(0.3,mix(1.3,2.0,soft),length(d));
        return mix(uTopoBg,uTopoDot,dotMask);
      }
      return bg;
    }
    vec3 sampleBg(vec2 screenUV) {`)
    .replace('return texture2D(uBgTex, uv).rgb;','return topologySurface(texture2D(uBgTex, uv).rgb,screenUV,0.0);')
    .replace('vec3 sampleBgBlurred(vec2 uv, float radius) {',`vec3 sampleBgBlurred(vec2 uv, float radius) {
      if(uPreblur>0.5 && radius>=0.5)
        return topologySurface(texture2D(uSoftTex,vec2(uv.x,1.0-uv.y)).rgb,uv,1.0);`)
    .replace('  if (sd > 0.0) {',`  if(uBackdropPass>0.5){
      gl_FragColor=vec4(sampleBg(screenPx/uResolution),1.0-smoothstep(-0.5,0.7,sd));return;
    }
    if(uShadowPass>0.5 && sd<=0.0){gl_FragColor=vec4(0.0);return;}
    if (sd > 0.0) {`)
    .replace('float shadowFalloff = exp(-sd * sd / 800.0);',
      'float shadowFalloff = uShadowPass>0.5 ? exp(-sd*sd/220.0) : 0.0;')
    .replace('gl_FragColor = vec4(color, alpha);',`gl_FragColor = vec4(color, alpha * ${parameters.transparency});`);
  function publish(next,why){
    if(state===next&&reason===why)return;
    state=next;reason=why;root.dataset.glassState=next;root.dataset.glassReason=why;
    window.dispatchEvent(new CustomEvent('hardware-glass-status',{detail:{state:next,reason:why}}));
  }
  function schedule(){if(!frame)frame=requestAnimationFrame(()=>{frame=0;update();});}
  function release(){
    const old=canvas, context=gl;canvas=null;gl=null;program=null;ready=false;sourceKey='';++sourceVersion;
    old?.remove();context?.getExtension('WEBGL_lose_context')?.loseContext();
  }
  function initialize(){
    if(gl)return true;
    const surface=document.createElement('canvas');surface.className='liquid-glass-canvas';surface.setAttribute('aria-hidden','true');
    try{
      const context=surface.getContext('webgl',{alpha:true,antialias:false,premultipliedAlpha:true,powerPreference:'low-power'});
      if(!context){failed='no-webgl';return false;}
      canvas=surface;gl=context;
      const ext=gl.getExtension('WEBGL_debug_renderer_info');
      software=!!ext&&/swiftshader|llvmpipe|softpipe|software/i.test(String(gl.getParameter(ext.UNMASKED_RENDERER_WEBGL)));
      softwareKnown=true;
      const compile=(type,source)=>{const s=gl.createShader(type);gl.shaderSource(s,source);gl.compileShader(s);
        if(!gl.getShaderParameter(s,gl.COMPILE_STATUS))throw Error('shader');return s;};
      program=gl.createProgram();gl.attachShader(program,compile(gl.VERTEX_SHADER,vertexSource));
      gl.attachShader(program,compile(gl.FRAGMENT_SHADER,shaderSource));gl.linkProgram(program);
      if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error('link');
      gl.useProgram(program);buffer=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,buffer);
      gl.bufferData(gl.ARRAY_BUFFER,new Float32Array([-1,-1,1,-1,-1,1,-1,1,1,-1,1,1]),gl.STATIC_DRAW);
      const a=gl.getAttribLocation(program,'a');gl.enableVertexAttribArray(a);gl.vertexAttribPointer(a,2,gl.FLOAT,false,0,0);
      uniforms=Object.fromEntries(['uResolution','uGlassCenter','uGlassSize','uRadius','uBezel','uThickness','uIOR',
        'uBlur','uSpecular','uTint','uShadow','uBgTex','uSoftTex','uPreblur','uBgAspect','uTopology','uTopoBg','uTopoDot','uBackdropPass','uShadowPass']
        .map(k=>[k,gl.getUniformLocation(program,k)]));
      sharp=gl.createTexture();soft=gl.createTexture();
      surface.addEventListener('webglcontextlost',e=>{
        if(canvas!==surface)return;e.preventDefault();failed='context-lost';release();publish('classic',failed);
      });
      document.body.prepend(surface);return true;
    }catch{failed='shader-failed';release();return false;}
  }
  function upload(texture,unit,image){
    gl.activeTexture(gl.TEXTURE0+unit);gl.bindTexture(gl.TEXTURE_2D,texture);
    gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL,true);
    for(const p of [gl.TEXTURE_WRAP_S,gl.TEXTURE_WRAP_T])gl.texParameteri(gl.TEXTURE_2D,p,gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MAG_FILTER,gl.LINEAR);
    gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,image);
  }
  function textureImages(back){
    const d=renderScale(),c=document.createElement('canvas');c.width=Math.max(1,Math.round(innerWidth*d));c.height=Math.max(1,Math.round(innerHeight*d));
    const ctx=c.getContext('2d');ctx.scale(c.width/innerWidth,c.height/innerHeight);
    ctx.fillStyle=back.color;ctx.fillRect(0,0,innerWidth,innerHeight);
    for(const l of [...back.layers].reverse()){if(l.im)ctx.drawImage(l.im,l.x,l.y,l.w,l.h);else gradient(ctx,l);}
    const b=document.createElement('canvas');b.width=c.width;b.height=c.height;
    const bc=b.getContext('2d');
    preblur='filter' in bc;
    if(!preblur)return [c,c];
    bc.drawImage(c,0,0);bc.filter=`blur(${parameters.blur*d}px)`;bc.drawImage(c,0,0);bc.filter='none';
    return [c,b];
  }
  function sourceSignature(){
    const s=getComputedStyle(document.body),box=document.body.getBoundingClientRect();
    const fixed=split(s.backgroundAttachment)[0]==='fixed';
    return [s.backgroundImage,s.backgroundSize,s.backgroundPosition,s.backgroundAttachment,s.backgroundColor,
      innerWidth,innerHeight,renderScale(),fixed?'fixed':[box.width,box.height,box.top].join(',')].join('|');
  }
  async function refreshSource(key){
    const version=++sourceVersion;sourceKey=key;ready=false;
    let stage='image';
    try{
      const back=await backdrop();if(version!==sourceVersion||!gl)return;
      stage='canvas';
      const [a,b]=textureImages(back),max=gl.getParameter(gl.MAX_TEXTURE_SIZE);
      if(a.width>max||a.height>max)throw Error('texture-size');
      if(canvas.width!==a.width||canvas.height!==a.height){canvas.width=a.width;canvas.height=a.height;}
      stage='texture';
      upload(sharp,0,a);upload(soft,1,b);
      if(gl.getError()!==gl.NO_ERROR)throw Error('texture');
      ready=true;schedule();
    }catch{
      if(version!==sourceVersion)return;failed='source-'+stage;failureKey=key;release();publish('classic',failed);
    }
  }
  function colorVector(value){
    const c=document.createElement('canvas');c.width=c.height=1;const x=c.getContext('2d');
    x.fillStyle=value;x.fillRect(0,0,1,1);return [...x.getImageData(0,0,1,1).data].slice(0,3).map(v=>v/255);
  }
  let paletteKey='',palette=null;
  function topologyPalette(){
    const s=getComputedStyle(document.body),bg=s.getPropertyValue('--or-bg').trim(),dot=s.getPropertyValue('--or-border').trim();
    const key=bg+'|'+dot;if(key!==paletteKey){paletteKey=key;palette=[colorVector(bg),colorVector(dot)];}return palette;
  }
  function draw(){
    if(!ready||!gl||!program||!canvas)return;
    const w=canvas.width,h=canvas.height,sx=w/innerWidth,sy=h/innerHeight;
    gl.viewport(0,0,w,h);gl.disable(gl.SCISSOR_TEST);gl.clearColor(0,0,0,0);gl.clear(gl.COLOR_BUFFER_BIT);
    gl.useProgram(program);gl.enable(gl.BLEND);gl.blendFuncSeparate(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA,gl.ONE,gl.ONE_MINUS_SRC_ALPHA);
    const one=(k,v)=>gl.uniform1f(uniforms[k],v),two=(k,a,b)=>gl.uniform2f(uniforms[k],a,b),four=(k,a,b,c,d)=>gl.uniform4f(uniforms[k],a,b,c,d);
    two('uResolution',innerWidth,innerHeight);one('uBgAspect',innerWidth/innerHeight);
    gl.uniform1i(uniforms.uBgTex,0);gl.uniform1i(uniforms.uSoftTex,1);one('uPreblur',preblur?1:0);
    one('uIOR',1.5);one('uBlur',parameters.blur);one('uSpecular',parameters.edge);one('uTint',0);one('uShadow',parameters.shadow);
    const topology=document.querySelector('.orbit-dashboard .or-canvas'),tr=topology?.getBoundingClientRect();
    if(tr&&tr.width&&tr.height){
      four('uTopology',tr.left,tr.top,tr.width,tr.height);
      const [bg,dot]=topologyPalette();gl.uniform3fv(uniforms.uTopoBg,bg);gl.uniform3fv(uniforms.uTopoDot,dot);
    }else four('uTopology',0,0,0,0);
    gl.enable(gl.SCISSOR_TEST);
    function rect(r,radius,scale,clip,pass){
      const pad=pass==='shadow'?Math.max(4,40*scale):1,l=Math.max(0,r.left-pad,clip?.left??0),t=Math.max(0,r.top-pad,clip?.top??0);
      const right=Math.min(innerWidth,r.right+pad,clip?.right??innerWidth),bottom=Math.min(innerHeight,r.bottom+pad,clip?.bottom??innerHeight);
      if(right<=l||bottom<=t||!r.width||!r.height)return;
      const x=Math.floor(l*sx),y=Math.floor((innerHeight-bottom)*sy),sw=Math.min(w-x,Math.ceil((right-l)*sx)),sh=Math.min(h-y,Math.ceil((bottom-t)*sy));
      gl.scissor(x,y,sw,sh);two('uGlassCenter',r.left+r.width/2,r.top+r.height/2);two('uGlassSize',r.width,r.height);
      one('uRadius',radius);one('uBezel',Math.max(1,Math.min(parameters.thickness*scale,radius-1)));
      one('uThickness',parameters.thickness*parameters.refraction*scale);one('uBackdropPass',pass==='back'?1:0);
      one('uShadowPass',pass==='shadow'?1:0);
      gl.drawArrays(gl.TRIANGLES,0,6);
    }
    if(tr&&tr.width&&tr.height)rect(tr,parseFloat(getComputedStyle(topology).borderTopLeftRadius)||16,1,null,'back');
    const cards=[];
    for(const e of document.querySelectorAll('.orbit-dashboard :is(.or-card,.or-stat)')){
      if(e.closest('.or-card-measure'))continue;
      const r=e.getBoundingClientRect(),scale=e.closest('.or-canvas-stage')?r.width/(e.offsetWidth||1):1;if(!scale||!r.width||!r.height)continue;
      const radius=(parseFloat(getComputedStyle(e).borderTopLeftRadius)||0)*scale;
      cards.push({r,radius:Math.max(2,radius),scale,clip:e.closest('.or-canvas')?.getBoundingClientRect()});
    }
    for(const pass of ['shadow','surface'])for(const c of cards)rect(c.r,c.radius,c.scale,c.clip,pass);
    gl.disable(gl.SCISSOR_TEST);
    if(gl.getError()!==gl.NO_ERROR)throw Error('draw');
  }
  function update(){
    const mode=window.HardwareDesign?.getProductMode()||'auto',page=document.getElementById('devicesPage');
    if(!document.body.classList.contains('orbit-ui')||!page||page.hidden){
      if(canvas)canvas.hidden=true;return;
    }
    if(failed.startsWith('source-')&&sourceSignature()!==failureKey)failed='';
    const accessible=preferences.some(m=>m.matches);
    const lowPower=navigator.connection?.saveData||(navigator.deviceMemory>0&&navigator.deviceMemory<=2)||
      (navigator.hardwareConcurrency>0&&navigator.hardwareConcurrency<=2);
    if(mode==='classic'||accessible||(mode==='auto'&&lowPower)||failed||(mode==='auto'&&softwareKnown&&software)){
      if(canvas)release();publish('classic',failed||(accessible?'accessibility':mode==='classic'?'selected':lowPower?'low-power':'software'));return;
    }
    if(!initialize()){publish('classic',failed||'no-webgl');return;}
    if(mode==='auto'&&software){release();publish('classic','software');return;}
    // Fullscreen elements occupy the browser's top layer. Keep the shared
    // canvas inside the topology while it is in that layer.
    const fullscreen=document.fullscreenElement?.matches('.or-canvas')?document.fullscreenElement:null;
    const host=fullscreen||document.body;
    if(canvas.parentElement!==host)host.prepend(canvas);
    const key=sourceSignature();
    if(key!==sourceKey){if(canvas)canvas.hidden=true;publish('classic','loading');refreshSource(key);return;}
    if(!ready)return;
    try{canvas.hidden=false;publish('liquid',software?'software-webgl':'webgl');draw();}
    catch{failed='draw-failed';release();publish('classic',failed);}
  }
  function start(){
    if(window.HardwareDesign===undefined)return;
    root.dataset.glassState='classic';
    observer=new MutationObserver(records=>{
      if(records.some(r=>(r.type==='attributes'&&(r.target===root||r.target===document.body||r.target.id==='devicesPage'||r.target.matches?.('.or-canvas-stage'))) ||
        [...r.addedNodes,...r.removedNodes].some(n=>n.nodeType===1&&(n.matches?.('.or-card,.or-stat,.orbit-dashboard')||n.querySelector?.('.or-card,.or-stat')))))schedule();
    });
    observer.observe(root,{subtree:true,childList:true,attributes:true,attributeFilter:['data-design','data-lab-scene','class','style','hidden']});
    if(window.ResizeObserver){const resize=new ResizeObserver(schedule);resize.observe(document.body);resize.observe(document.getElementById('orbitDashboard'));}
    for(const event of ['resize','scroll','hardware-material-mode'])window.addEventListener(event,schedule,{passive:true,capture:event==='scroll'});
    window.visualViewport?.addEventListener('resize',schedule,{passive:true});
    window.visualViewport?.addEventListener('scroll',schedule,{passive:true});
    document.addEventListener('visibilitychange',schedule);
    document.addEventListener('fullscreenchange',schedule);
    for(const m of preferences)m.addEventListener?.('change',schedule);
    schedule();
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',start,{once:true});else start();
}

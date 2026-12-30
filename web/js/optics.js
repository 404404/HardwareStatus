/* Shared, event-driven surface rendering. No content is sampled or transformed. */
(function(){
  'use strict';
  const root=document.documentElement, NS='http://www.w3.org/2000/svg';
  if(root.classList.contains('orbit-embedded'))return;
  const designs=['neutral-glass','refractive-glass','optical-glass','web-liquid-glass'];
  const images=new Map(), filters=new Map();
  let canvas,gl,program,buffer,texture,blurTexture,uniforms,defs,kind='classic',status='idle';
  let frame=0,sourceKey='',sourceVersion=0,sourceReady=false,webglTried=false,software=false,filterSequence=0;
  let lastLayers=[],lastStyle='',lastRef=null,resizeObserver;
  const colorCache=new Map();
  function rgb(value){
    if(!colorCache.has(value)){
      const c=document.createElement('canvas');c.width=c.height=1;
      const ctx=c.getContext('2d');ctx.fillStyle=value;ctx.fillRect(0,0,1,1);
      colorCache.set(value,[...ctx.getImageData(0,0,1,1).data].map(n=>n/255));
    }
    return colorCache.get(value);
  }
  function dotColor(style){return style.backgroundImage.match(/rgba?\([^)]+\)/)?.[0]||style.getPropertyValue('--or-border').trim()||style.borderTopColor;}
  const media=q=>window.matchMedia?.(q);
  const reduced=[media('(prefers-reduced-transparency: reduce)'),media('(prefers-contrast: more)'),
    media('(prefers-reduced-motion: reduce)'),media('(forced-colors: active)'),media('(update: slow)')];
  const svgSupported=()=>!!(window.SVGElement && window.CSS?.supports('filter','url("#x")') &&
    (CSS.supports('mask-composite','exclude')||CSS.supports('-webkit-mask-composite','xor')));
  const neutralSupported=()=>!!(window.CSS && (CSS.supports('backdrop-filter','blur(1px)')||CSS.supports('-webkit-backdrop-filter','blur(1px)')));
  const lowPower=()=>navigator.connection?.saveData || (navigator.deviceMemory>0&&navigator.deviceMemory<=2) ||
    (navigator.hardwareConcurrency>0&&navigator.hardwareConcurrency<=2);
  const prefersSimple=()=>reduced[0]?.matches || reduced[1]?.matches || reduced[3]?.matches || reduced[4]?.matches;
  const renderScale=()=>Math.min(devicePixelRatio||1,1.5,4096/Math.max(1,innerWidth),2160/Math.max(1,innerHeight));
  function setStatus(s){
    if(status===s)return;status=s;root.dataset.opticsStatus=s;
    window.dispatchEvent(new CustomEvent('hardware-optics-status',{detail:s}));
  }
  function schedule(){if(!frame)frame=requestAnimationFrame(()=>{frame=0;update();});}
  function loadImage(url){
    if(!images.has(url)){
      if(images.size>=4)images.delete(images.keys().next().value);
      images.set(url,new Promise((resolve,reject)=>{
        const im=new Image();im.onload=()=>resolve(im);im.onerror=()=>reject(Error('image'));im.src=url;
      }));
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
  function textureCanvas(back,blur,sample=false){
    const c=document.createElement('canvas'),d=sample?32/Math.max(innerWidth,innerHeight):renderScale();
    c.width=Math.max(1,Math.round(innerWidth*d));c.height=Math.max(1,Math.round(innerHeight*d));
    const ctx=c.getContext('2d');ctx.scale(c.width/innerWidth,c.height/innerHeight);
    ctx.fillStyle=back.color;ctx.fillRect(0,0,innerWidth,innerHeight);
    for(const l of [...back.layers].reverse()){
      if(l.im)ctx.drawImage(l.im,l.x,l.y,l.w,l.h);else gradient(ctx,l);
    }
    if(!blur)return c;
    const b=document.createElement('canvas');b.width=c.width;b.height=c.height;
    const bc=b.getContext('2d');bc.drawImage(c,0,0);
    if('filter' in bc){bc.filter='blur('+(10*d)+'px)';bc.drawImage(c,0,0);bc.filter='none';}
    return b;
  }
  function adjustContrast(back){
    const c=textureCanvas(back,false,true),ctx=c.getContext('2d');
    const pixels=ctx.getImageData(0,0,c.width,c.height).data,values=[];
    for(let i=0;i<pixels.length;i+=4)values.push(.2126*pixels[i]+.7152*pixels[i+1]+.0722*pixels[i+2]);
    values.sort((a,b)=>a-b);
    const dark=values[Math.floor((values.length-1)*.95)],light=values[Math.floor((values.length-1)*.05)];
    const clamp=(v,min,max)=>Math.max(min,Math.min(max,v));
    root.style.setProperty('--opt-dark-alpha',clamp((dark-95)/Math.max(1,dark-23),.43,.80).toFixed(3));
    root.style.setProperty('--opt-light-alpha',clamp((190-light)/Math.max(1,249-light),.47,.86).toFixed(3));
  }
  function initGL(){
    if(webglTried)return !!program;webglTried=true;
    canvas=document.createElement('canvas');canvas.className='optics-shared-canvas';canvas.setAttribute('aria-hidden','true');
    try{
      gl=canvas.getContext('webgl',{alpha:true,antialias:false,premultipliedAlpha:false,powerPreference:'low-power'});
      if(!gl){root.dataset.opticsCapability='no-context';return false;}
      canvas.width=64;canvas.height=64;
      const started=performance.now(),pixel=new Uint8Array(4);
      gl.clearColor(.25,.5,.75,1);gl.clear(gl.COLOR_BUFFER_BIT);
      gl.readPixels(0,0,1,1,gl.RGBA,gl.UNSIGNED_BYTE,pixel);
      if(pixel[3]!==255||gl.getError()!==gl.NO_ERROR)throw Error('probe');
      const slow=performance.now()-started>120;
      const ext=gl.getExtension('WEBGL_debug_renderer_info');
      if(ext)software=/swiftshader|llvmpipe|software|softpipe/i.test(String(gl.getParameter(ext.UNMASKED_RENDERER_WEBGL)));
      software=software||slow;
      const vs='attribute vec2 a; void main(){gl_Position=vec4(a,0.,1.);}';
      const fs=[
        'precision highp float; uniform sampler2D sharp; uniform sampler2D soft;',
        'uniform vec2 viewport; uniform vec2 scale; uniform vec4 rect; uniform float radius;',
        'uniform vec4 topology; uniform vec4 topoBg; uniform vec4 topoDot; uniform float backPass;',
        'vec3 sampleSurface(vec2 uv,float crisp){vec2 p=uv*viewport-topology.xy;',
        'vec3 base=mix(texture2D(soft,uv).rgb,texture2D(sharp,uv).rgb,crisp);',
        'if(topology.z>0. && p.x>=0. && p.y>=0. && p.x<topology.z && p.y<topology.w){',
        'vec2 d=mod(p,20.)-10.; float dotMask=1.-smoothstep(.3,mix(3.,1.3,crisp),length(d));',
        'base=mix(base,topoBg.rgb,topoBg.a);return mix(base,topoDot.rgb,dotMask*topoDot.a);}',
        'return base;}',
        'void main(){vec2 p=vec2(gl_FragCoord.x/scale.x,viewport.y-gl_FragCoord.y/scale.y);',
        'vec2 halfSize=rect.zw*.5; vec2 v=p-rect.xy-halfSize;',
        'vec2 q=abs(v)-(halfSize-vec2(radius));',
        'float dist=length(max(q,0.))+min(max(q.x,q.y),0.)-radius;',
        'if(dist>1.)discard;',
        'if(backPass>.5){vec2 d=mod(p-topology.xy,20.)-10.;',
        'float da=(1.-smoothstep(.3,1.3,length(d)))*topoDot.a;',
        'float a=da+topoBg.a*(1.-da);vec3 col=(topoDot.rgb*da+topoBg.rgb*topoBg.a*(1.-da))/max(a,.0001);',
        'gl_FragColor=vec4(col,a*(1.-smoothstep(-.5,.7,dist)));return;} vec2 n;',
        'if(max(q.x,q.y)>0.) n=normalize(max(q,0.)+vec2(.0001))*sign(v);',
        'else n=q.x>q.y?vec2(sign(v.x),0.):vec2(0.,sign(v.y));',
        'float d=max(0.,-dist); float t=(d-4.)/5.5; float bend=exp(-t*t);',
        'vec2 uv=clamp((p-n*11.*bend)/viewport,vec2(.001),vec2(.999));',
        'vec3 col=sampleSurface(uv,bend*.85);',
        'float dir=max(0.,dot(n,normalize(vec2(-.8,-.6))));',
        'float rim=exp(-d*1.5); float st=(d-2.8)/1.8; float sheen=exp(-st*st)*dir*.13;',
        'col=mix(col,vec3(1.),rim*dir*.38+sheen);',
        'col*=1.-rim*(1.-dir)*.17; gl_FragColor=vec4(col,1.-smoothstep(-.5,.7,dist));}'
      ].join(' ');
      function shader(type,src){
        const sh=gl.createShader(type);gl.shaderSource(sh,src);gl.compileShader(sh);
        if(!gl.getShaderParameter(sh,gl.COMPILE_STATUS))throw Error('shader');return sh;
      }
      program=gl.createProgram();gl.attachShader(program,shader(gl.VERTEX_SHADER,vs));
      gl.attachShader(program,shader(gl.FRAGMENT_SHADER,fs));gl.linkProgram(program);
      if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error('program');
      gl.useProgram(program);buffer=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,buffer);
      uniforms=Object.fromEntries(['viewport','scale','sharp','soft','rect','radius','topology','topoBg','topoDot','backPass'].map(k=>[k,gl.getUniformLocation(program,k)]));
      gl.bufferData(gl.ARRAY_BUFFER,new Float32Array([-1,-1,1,-1,-1,1,-1,1,1,-1,1,1]),gl.STATIC_DRAW);
      const a=gl.getAttribLocation(program,'a');gl.enableVertexAttribArray(a);gl.vertexAttribPointer(a,2,gl.FLOAT,false,0,0);
      texture=gl.createTexture();blurTexture=gl.createTexture();
      const owned=canvas;
      canvas.addEventListener('webglcontextlost',e=>{if(canvas!==owned)return;e.preventDefault();program=null;setStatus('context-lost');root.dataset.opticsKind=neutralSupported()?'neutral':'classic';});
      document.body.prepend(canvas);root.dataset.opticsCapability=software?'software-webgl':'webgl';return true;
    }catch(_e){releaseGL();root.dataset.opticsCapability='shader-fallback';return false;}
  }
  function releaseGL(keepProbe=false){
    if(!keepProbe)webglTried=false;
    if(!gl)return;
    const context=gl,old=canvas;canvas=null;gl=null;program=null;uniforms=null;
    old?.remove();context.getExtension('WEBGL_lose_context')?.loseContext();
  }
  function upload(tex,unit,img){
    gl.activeTexture(gl.TEXTURE0+unit);gl.bindTexture(gl.TEXTURE_2D,tex);
    gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL,false);
    gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_S,gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_T,gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MAG_FILTER,gl.LINEAR);
    gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,img);
  }
  function drawGL(){
    if(!program||!sourceReady||!canvas)return;
    const d=renderScale(),w=Math.round(innerWidth*d),h=Math.round(innerHeight*d);
    if(canvas.width!==w||canvas.height!==h)return;
    const sx=w/innerWidth,sy=h/innerHeight;
    gl.viewport(0,0,w,h);gl.disable(gl.SCISSOR_TEST);gl.clearColor(0,0,0,0);gl.clear(gl.COLOR_BUFFER_BIT);
    gl.useProgram(program);gl.uniform2f(uniforms.viewport,innerWidth,innerHeight);
    gl.uniform2f(uniforms.scale,sx,sy);
    gl.uniform1i(uniforms.sharp,0);gl.uniform1i(uniforms.soft,1);
    const topology=document.querySelector('.orbit-dashboard .or-canvas');
    if(topology&&topology.clientWidth&&topology.clientHeight){
      const r=topology.getBoundingClientRect(),s=getComputedStyle(topology);
      gl.uniform4f(uniforms.topology,r.left,r.top,r.width,r.height);
      gl.uniform4fv(uniforms.topoBg,rgb(s.backgroundColor));
      gl.uniform4fv(uniforms.topoDot,rgb(dotColor(s)));
      const l=Math.max(0,r.left),t=Math.max(0,r.top),right=Math.min(innerWidth,r.right),bottom=Math.min(innerHeight,r.bottom);
      if(right>l&&bottom>t){
        gl.enable(gl.SCISSOR_TEST);
        gl.scissor(Math.floor(l*sx),Math.floor((innerHeight-bottom)*sy),Math.ceil((right-l)*sx),Math.ceil((bottom-t)*sy));
        gl.uniform4f(uniforms.rect,r.left,r.top,r.width,r.height);
        gl.uniform1f(uniforms.radius,parseFloat(s.borderTopLeftRadius)||15);
        gl.uniform1f(uniforms.backPass,1);gl.drawArrays(gl.TRIANGLES,0,6);
      }
    }else{
      gl.uniform4f(uniforms.topology,0,0,0,0);
    }
    gl.uniform1f(uniforms.backPass,0);
    gl.enable(gl.SCISSOR_TEST);
    for(const e of surfaces()){
      const r=e.getBoundingClientRect();if(!r.width||!r.height)continue;
      const clip=e.closest('.or-canvas')?.getBoundingClientRect();
      const l=Math.max(0,r.left,clip?.left??0),t=Math.max(0,r.top,clip?.top??0);
      const right=Math.min(innerWidth,r.right,clip?.right??innerWidth),bottom=Math.min(innerHeight,r.bottom,clip?.bottom??innerHeight);
      if(right<=l||bottom<=t)continue;
      const radius=(parseFloat(getComputedStyle(e).borderTopLeftRadius)||0)*r.width/(e.offsetWidth||r.width);
      gl.scissor(Math.floor(l*sx),Math.floor((innerHeight-bottom)*sy),Math.ceil((right-l)*sx),Math.ceil((bottom-t)*sy));
      gl.uniform4f(uniforms.rect,r.left,r.top,r.width,r.height);
      gl.uniform1f(uniforms.radius,radius);
      gl.drawArrays(gl.TRIANGLES,0,6);
    }
    gl.disable(gl.SCISSOR_TEST);
  }
  function surfaces(){return [...document.querySelectorAll('.orbit-dashboard :is(.or-card,.or-stat)')].filter(e=>!e.closest('.or-card-measure'));}
  function edgeMap(w,h,radius){
    const key=w+'x'+h+'r'+radius;if(filters.has(key))return filters.get(key);
    if(!defs){
      const svg=document.createElementNS(NS,'svg');svg.setAttribute('width','0');svg.setAttribute('height','0');
      svg.style.cssText='position:absolute;pointer-events:none;overflow:hidden';
      defs=document.createElementNS(NS,'defs');svg.append(defs);document.body.prepend(svg);
    }
    const pad=16,ww=w+pad*2,hh=h+pad*2;
    if(ww>1600||hh>1600)return '';
    const c=document.createElement('canvas');c.width=ww;c.height=hh;
    const ctx=c.getContext('2d'),im=ctx.createImageData(ww,hh),r=Math.min(radius,w/2,h/2);
    for(let y=0;y<hh;y++)for(let x=0;x<ww;x++){
      const vx=x-pad-w/2,vy=y-pad-h/2,qx=Math.abs(vx)-(w/2-r),qy=Math.abs(vy)-(h/2-r);
      const ax=Math.max(qx,0),ay=Math.max(qy,0),len=Math.hypot(ax,ay);
      const dist=len+Math.min(Math.max(qx,qy),0)-r;
      let nx=0,ny=0;if(len>0){nx=ax/len*Math.sign(vx);ny=ay/len*Math.sign(vy);}
      else if(qx>qy)nx=Math.sign(vx);else ny=Math.sign(vy);
      const z=(-dist-4)/5.5,weight=Math.exp(-z*z),i=(y*ww+x)*4;
      im.data[i]=128+Math.round(nx*98*weight);im.data[i+1]=128+Math.round(ny*98*weight);
      im.data[i+2]=128;im.data[i+3]=255;
    }
    ctx.putImageData(im,0,0);
    const id='opt-displace-'+filterSequence++,f=document.createElementNS(NS,'filter');
    for(const [k,v] of Object.entries({id,filterUnits:'userSpaceOnUse','color-interpolation-filters':'sRGB',x:0,y:0,width:ww,height:hh}))f.setAttribute(k,v);
    const image=document.createElementNS(NS,'feImage');image.setAttribute('href',c.toDataURL('image/png'));
    for(const [k,v] of Object.entries({x:0,y:0,width:ww,height:hh,preserveAspectRatio:'none',result:'map'}))image.setAttribute(k,v);
    const displacement=document.createElementNS(NS,'feDisplacementMap');
    for(const [k,v] of Object.entries({in:'SourceGraphic',in2:'map',scale:22,xChannelSelector:'R',yChannelSelector:'G'}))displacement.setAttribute(k,v);
    f.append(image,displacement);defs.append(f);filters.set(key,id);return id;
  }
  function drawEdges(){
    const active=new Set();
    for(const e of surfaces()){
      let edge=e.querySelector(':scope > .opt-edge');
      if(!edge){edge=document.createElement('div');edge.className='opt-edge';edge.setAttribute('aria-hidden','true');
        const sample=document.createElement('div');sample.className='opt-sample';edge.append(sample);e.prepend(edge);}
      const sample=edge.firstElementChild,r=e.getBoundingClientRect(),sx=r.width/(e.offsetWidth||1),sy=r.height/(e.offsetHeight||1);
      if(!sx||!sy||!e.offsetWidth||!e.offsetHeight)continue;
      const id=edgeMap(e.offsetWidth,e.offsetHeight,parseFloat(getComputedStyle(e).borderTopLeftRadius)||0);if(!id)continue;
      active.add(id);
      const left=r.left-16*sx,top=r.top-16*sy;
      sample.style.filter='url("#'+id+'")';
      const topology=e.closest('.or-canvas');
      if(topology){
        const box=topology.getBoundingClientRect(),style=getComputedStyle(topology);
        sample.style.backgroundColor='transparent';
        sample.style.backgroundImage='radial-gradient('+dotColor(style)+' 1px,transparent 1px),linear-gradient('+style.backgroundColor+','+style.backgroundColor+'),'+lastStyle;
        sample.style.backgroundSize=(20/sx)+'px '+(20/sy)+'px,100% 100%,'+lastLayers.map(l=>(l.w/sx)+'px '+(l.h/sy)+'px').join(',');
        sample.style.backgroundPosition=((box.left-left)/sx)+'px '+((box.top-top)/sy)+'px,0 0,'+lastLayers.map(l=>((l.x-left)/sx)+'px '+((l.y-top)/sy)+'px').join(',');
      }else{
        sample.style.backgroundColor='transparent';sample.style.backgroundImage=lastStyle;
        sample.style.backgroundSize=lastLayers.map(l=>(l.w/sx)+'px '+(l.h/sy)+'px').join(',');
        sample.style.backgroundPosition=lastLayers.map(l=>((l.x-left)/sx)+'px '+((l.y-top)/sy)+'px').join(',');
      }
    }
    for(const [key,id] of filters){
      if(filters.size<=48)break;
      if(!active.has(id)){document.getElementById(id)?.remove();filters.delete(key);}
    }
  }
  function clearEdges(){document.querySelectorAll('.opt-edge').forEach(e=>e.remove());}
  async function refreshSource(){
    const s=getComputedStyle(document.body),box=document.body.getBoundingClientRect();
    const key=[s.backgroundImage,s.backgroundSize,s.backgroundPosition,s.backgroundAttachment,s.backgroundColor,
      innerWidth,innerHeight,document.documentElement.classList.contains('has-custom-background'),
      s.backgroundAttachment==='fixed'?0:Math.round(box.top)].join('|');
    if(key===sourceKey)return;sourceKey=key;const version=++sourceVersion;sourceReady=false;
    try{
      const back=await backdrop();if(version!==sourceVersion)return;
      lastLayers=back.layers;lastStyle=back.css;lastRef=back.ref;adjustContrast(back);
      if(kind==='webgl'&&program){
        const max=gl.getParameter(gl.MAX_TEXTURE_SIZE),sharp=textureCanvas(back,false),soft=textureCanvas(back,true);
        if(sharp.width>max||sharp.height>max)throw Error('texture-size');
        canvas.width=sharp.width;canvas.height=sharp.height;
        upload(texture,0,sharp);upload(blurTexture,1,soft);
        if(gl.getError()!==gl.NO_ERROR)throw Error('texture');
      }
      sourceReady=true;schedule();
    }catch(_e){
      if(version!==sourceVersion)return;
      sourceKey='';kind=neutralSupported()?'neutral':'classic';root.dataset.opticsKind=kind;setStatus('source-fallback');
    }
  }
  function resolve(){
    const design=root.dataset.design;
    if(!designs.includes(design))return 'classic';
    if(prefersSimple() || (design==='web-liquid-glass'&&window.HardwareDesign?.getProductMode()==='auto'&&lowPower()))return 'classic';
    if((design==='web-liquid-glass'||design==='optical-glass')&&reduced[2]?.matches)return neutralSupported()?'neutral':'classic';
    if(design==='neutral-glass')return neutralSupported()?'neutral':'classic';
    if(design==='refractive-glass')return svgSupported()&&neutralSupported()?'svg':neutralSupported()?'neutral':'classic';
    const auto=design==='web-liquid-glass'&&window.HardwareDesign?.getProductMode()==='auto';
    if(auto&&software)return 'classic';
    if(design==='optical-glass' && software && !program && root.dataset.opticsCapability==='software-webgl')webglTried=false;
    const gpu=initGL();
    if(gpu && (design==='optical-glass'||(!software&&!reduced[2]?.matches)))return 'webgl';
    if(gpu&&software){releaseGL(true);if(auto)return 'classic';}
    if(auto)
      return neutralSupported()?'neutral':'classic';
    if(svgSupported()&&neutralSupported())return 'svg';
    return neutralSupported()?'neutral':'classic';
  }
  function update(){
    const next=resolve(),changed=next!==kind;
    if(changed&&kind==='webgl'&&next!=='webgl')releaseGL();
    if(changed){kind=next;root.dataset.opticsKind=kind;sourceKey='';sourceReady=false;++sourceVersion;clearEdges();}
    if(!designs.includes(root.dataset.design)){delete root.dataset.opticsKind;setStatus('idle');return;}
    root.dataset.opticsKind=kind;
    if(kind==='classic'||kind==='neutral'){
      clearEdges();setStatus(kind);if(kind==='neutral')refreshSource();return;
    }
    setStatus(kind==='webgl'?(sourceReady?'webgl':'loading'):'svg');
    refreshSource();
    if(kind==='svg'&&lastStyle&&sourceReady)drawEdges();
    if(kind==='webgl'){clearEdges();drawGL();}
  }
  function settings(){
    const dialog=document.getElementById('backgroundDialog'),head=dialog?.querySelector('.or-background-heading');
    if(!head||!window.HardwareDesign)return;
    const field=document.createElement('label');field.className='optics-setting';
    field.innerHTML='<span>渲染材质 / Material</span><select aria-label="渲染材质 / Material"><option value="auto">Auto</option><option value="classic">Classic</option><option value="liquid">Liquid Glass</option></select><small role="status"></small>';
    head.after(field);const select=field.querySelector('select'),label=field.querySelector('small');
    select.value=window.HardwareDesign.getProductMode();
    const describe=()=>{label.textContent='Renderer / 渲染路径 · '+(root.dataset.opticsStatus||'classic');};
    select.onchange=()=>{window.HardwareDesign.setProductMode(select.value);schedule();};
    window.addEventListener('hardware-optics-status',describe);describe();
  }
  document.addEventListener('DOMContentLoaded',()=>{
    settings();
    new MutationObserver(records=>{
      if(records.some(r=>(r.type==='attributes' && (r.target===root || r.target===document.body || r.target.id==='devicesPage' ||
        r.target.matches?.('.or-canvas-stage'))) ||
        [...r.addedNodes,...r.removedNodes].some(n=>n.nodeType===1 &&
          (n.matches?.('.or-card,.or-stat,.orbit-dashboard')||n.querySelector?.('.or-card,.or-stat')))))schedule();
    }).observe(document.documentElement,{subtree:true,childList:true,attributes:true,
      attributeFilter:['data-design','data-lab-scene','class','style','hidden']});
    if(window.ResizeObserver){resizeObserver=new ResizeObserver(()=>{sourceKey='';schedule();});resizeObserver.observe(document.body);}
    window.addEventListener('resize',()=>{sourceKey='';schedule();},{passive:true});
    window.addEventListener('scroll',schedule,{passive:true,capture:true});
    window.addEventListener('wheel',schedule,{passive:true,capture:true});
    window.visualViewport?.addEventListener('resize',schedule,{passive:true});
    window.visualViewport?.addEventListener('scroll',schedule,{passive:true});
    window.addEventListener('pointermove',e=>{if(e.buttons||e.pointerType==='touch')schedule();},{passive:true});
    document.addEventListener('visibilitychange',schedule);
    for(const m of reduced){
      if(m?.addEventListener)m.addEventListener('change',schedule);
      else m?.addListener?.(schedule);
    }
    schedule();
  });
})();

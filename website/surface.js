// A single parametric trefoil. The same mesh drives the three inspection modes.
// Render on demand, leaving the page idle between gestures.
(() => {
  const figure = document.querySelector('.sculpture');
  const canvas = figure.querySelector('canvas');
  const modes = figure.querySelectorAll('[data-mode]');
  let mode = 0;
  const poster = figure.querySelector('.poster');
  const gl = canvas.getContext('webgl', {antialias: true, alpha: true});
  function select(i) {
    mode = i;
    modes.forEach((button, index) => button.setAttribute('aria-pressed', index === mode));
    if (figure.classList.contains('interactive')) draw();
    else poster.src = 'img/surface-' + mode + '.webp';
  }
  modes.forEach((b, i) => b.addEventListener('click', () => select(i)));
  if (!gl) return;

  const vertex = `
    attribute vec2 uv;
    uniform vec2 scale;
    uniform vec2 angle;
    varying vec3 normal;
    varying vec2 coord;
    varying vec3 tangent;
    varying float occlusion;
    const float PI = 3.14159265;

    vec3 rotate(vec3 p) {
      float c = cos(angle.x), s = sin(angle.x);
      float a = cos(angle.y), b = sin(angle.y);
      p.xz = mat2(c,s,-s,c)*p.xz;
      p.yz = mat2(a,b,-b,a)*p.yz;
      p.xy = mat2(.955,.296,-.296,.955)*p.xy; return p;
    }
    vec3 path(float t) {
      return vec3(sin(t)+2.*sin(t*2.), cos(t)-2.*cos(2.*t), -1.07*sin(3.*t));
    }
    vec3 point(float t,float v) {
      vec3 along = normalize(path(t+.001)-path(t-.001));
      vec3 side = normalize(cross(along, vec3(0,0,1)));
      vec3 up = cross(along, side);
      float k = .45+.94*sin(3.*t-.4);
      vec2 d = mat2(cos(k),sin(k),-sin(k),cos(k))*vec2(.83*cos(v), .53*sin(v));
      return path(t) + d.x*side + d.y*up;
    }
    void main() {
      coord=uv;
      float t=uv.x*2.*PI, v=uv.y*2.*PI;
      vec3 p=point(t,v);
      vec3 u=normalize(point(t+.004,v)-point(t-.004,v));
      vec3 w=normalize(point(t,v+.004)-point(t,v-.004));
      vec3 n=normalize(cross(w,u));
      if(dot(n,p-path(t))<0.) n=-n;
      float ao = 0.;
      for (int i=0; i<32; ++i) {
        vec3 delta=path(float(i)*PI/16.)-p;
        float d2=dot(delta,delta);
        ao+=max(dot(n,delta)+.14,0.)/(d2*d2+.1);
      }
      occlusion=exp(-.47*ao);
      normal=rotate(n);
      tangent=rotate(u);
      vec3 position=rotate(p);
      gl_Position=vec4((position.xy+vec2(.06,.17))*scale, -position.z*.12, 1.);
    }`;

  const fragment = `
    #extension GL_OES_standard_derivatives : enable
    precision highp float;
    varying vec3 normal;
    varying vec2 coord;
    varying vec3 tangent;
    varying float occlusion;
    uniform int mode;
    float band(float x, float mid, float width) {
      float a=(x-mid)/width;
      return exp(-a*a);
    }
    void main() {
      vec3 N=normalize(normal);
      float angle=coord.y*6.2831853;
      float aa=1.-smoothstep(.15,.48,fwidth(coord.y)*62.);
      float rib=cos(angle*62.);
      vec3 B=normalize(cross(N,tangent));
      vec3 n=normalize(N + B*.14*aa*sin(angle*62.));
      vec3 r=reflect(vec3(0.,0.,-1.),n);
      vec3 R=reflect(vec3(0.,0.,-1.),N);
      float edge=pow(1.-abs(N.z),3.);
      float ao=occlusion;
      float y=r.y+.27*r.x+.09*r.z;
      float sky=R.y+.27*R.x+.09*R.z;
      float val=.11+.14*(sky+.62)+.44*band(sky,.72,.39);
      val+=.7*band(y,.60,.14)+.6*band(y,.34,.042);
      val+=1.1*band(y,-.73,.06)+.36*band(sky,-.86,.21);
      val+=.9*band(r.x-.35*r.y,.68,.12)*smoothstep(-.3,.5,-r.z);
      val+=.8*band(r.x+.15*r.y,-.78,.15)*smoothstep(-.2,.35,r.z);
      val*=.48+.52*smoothstep(-.75,.55,N.y-.22*N.x);
      val+=.23*edge;
      val*=pow(ao,1.5)*(1.+aa*(.26*rib-.16));
      vec3 core=vec3(1.0,.73,.39);
      vec3 rgb=core*pow(max(0.,val),.73) + vec3(.18,.36,.56)*smoothstep(.25,1.5,val);
      rgb+=vec3(.043,.045,.05)*ao;
      rgb+=.024*(fract(sin(dot(gl_FragCoord.xy,vec2(12.9898,78.233)))*43758.5453)-.5);
      if(mode==1) {
        vec2 grid=coord*vec2(96.,20.);
        vec2 lines=abs(fract(grid-.5)-.5)/fwidth(grid);
        float l=1.-smoothstep(.12,1.,min(lines.x,lines.y));
        rgb=mix(vec3(.085,.089,.10)+.07*N.y,vec3(.96,.77,.44),l*(.34+.66*ao));
        rgb+=.3*edge;
      } else if(mode==2) {
        float zebra=sin((R.y+.22*R.x)*31.416);
        float d=fwidth(zebra);
        rgb=vec3(.09+.85*smoothstep(-d,d,zebra))*(.48+.52*ao);
      }
      gl_FragColor=vec4(rgb,1.);
    }`;
  if (!gl.getExtension('OES_standard_derivatives')) return;
  const program = gl.createProgram();
  function attach(type, source) {
    const shader = gl.createShader(type);
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    gl.attachShader(program, shader);
  }
  attach(gl.VERTEX_SHADER, vertex);
  attach(gl.FRAGMENT_SHADER, fragment);
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) return;
  gl.useProgram(program);
  const cols = 360, rows = 112;
  const vertices = [], faces = [];
  for (let i = 0; i <= cols; i++) {
    for (let j = 0; j <= rows; j++) {
      vertices.push(i / cols, j / rows);
      if (i && j) {
        const a = i * (rows + 1) + j, b = a - rows - 1;
        faces.push(a, a-1, b, b, a-1, b-1);
      }
    }
  }
  function upload(target, data) {
    gl.bindBuffer(target, gl.createBuffer());
    gl.bufferData(target, data, gl.STATIC_DRAW);
  }
  upload(gl.ARRAY_BUFFER, new Float32Array(vertices));
  upload(gl.ELEMENT_ARRAY_BUFFER, new Uint16Array(faces));
  const uv = gl.getAttribLocation(program, 'uv');
  gl.enableVertexAttribArray(uv);
  gl.vertexAttribPointer(uv, 2, gl.FLOAT, false, 0, 0);
  gl.enable(gl.DEPTH_TEST);
  const uniform = name => gl.getUniformLocation(program, name);
  const angle = uniform('angle'), scale = uniform('scale'), style = uniform('mode');
  const initial = [-.36,.58];
  let [x,y] = initial;
  function draw() {
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.uniform2f(angle, x, y);
    gl.uniform1i(style, mode);
    gl.drawElements(gl.TRIANGLES, faces.length, gl.UNSIGNED_SHORT, 0);
  }
  function resize() {
    const ratio = Math.min(2, Math.max(1.5, window.devicePixelRatio || 1));
    canvas.width = Math.round(canvas.clientWidth * ratio);
    canvas.height = Math.round(canvas.clientHeight * ratio);
    gl.viewport(0,0,canvas.width,canvas.height);
    const size = Math.min(canvas.width,canvas.height) / 4.04;
    gl.uniform2f(scale, size / canvas.width, size / canvas.height);
    draw();
  }
  resize();
  figure.classList.add('interactive');
  canvas.tabIndex = 0;
  new ResizeObserver(resize).observe(canvas);
  let drag = null;
  canvas.addEventListener('pointerdown', e => {
    if (!e.isPrimary) return;
    canvas.setPointerCapture(e.pointerId);
    drag = [x,y,e.clientX,e.clientY];
  });
  let frame = 0;
  canvas.addEventListener('pointermove', e => {
    if (!drag || !canvas.hasPointerCapture(e.pointerId)) return;
    x = drag[0] + (e.clientX-drag[2])*.009;
    y = drag[1] - (e.clientY-drag[3])*.009;
    if (!frame) frame = requestAnimationFrame(() => { frame = 0; draw(); });
  });
  canvas.addEventListener('lostpointercapture', () => drag = null);
  function reset() { [x,y] = initial; draw(); }
  figure.querySelector('.reset').addEventListener('click',reset);
  canvas.addEventListener('keydown', e => {
    if (e.key === 'Home') { e.preventDefault(); return reset(); }
    const direction = {ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,1],ArrowDown:[0,-1]}[e.key];
    if (!direction) return;
    e.preventDefault();
    x += direction[0]*.12;
    y += direction[1]*.12;
    draw();
  });
  canvas.addEventListener('webglcontextlost', () => {
    figure.classList.remove('interactive');
    canvas.tabIndex = -1;
    select(mode);
  });
})();

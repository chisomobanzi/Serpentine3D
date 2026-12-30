"""Replay public #277 scene data. Do not load any of the attached scripts."""
import hashlib
import io
import math
import os
import platform
from pathlib import Path
import tempfile
from unittest.mock import Mock, patch
from urllib.request import Request, urlopen
from zipfile import ZipFile

import numpy as np
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication

from serpentine3d.core.scene import Scene
from serpentine3d.core.selection import SelectionManager
from serpentine3d.fileio.native import load_scene
from serpentine3d.ui import viewport

app = QApplication([])
print(platform.platform(), platform.python_version(), 'Qt', app.platformName(), flush=True)
url = 'https://github.com/user-attachments/files/37012305/BUG4.zip'
with urlopen(Request(url, headers={'User-Agent': 'Serpentine3D-repro-277'}), timeout=60) as resp:
    data = resp.read(16_000_000)
digest = hashlib.sha256(data).hexdigest()
print('BUG4.zip SHA-256', digest, flush=True)
assert digest == 'dc8f42db97937a251aa438450dde611c825265cc2a8e9522902efa3653b0ef02'
archive = ZipFile(io.BytesIO(data))
tmp = tempfile.TemporaryDirectory()
base = Path(tmp.name)
os.environ['SERP3D_CONFIG'] = str(base / 'settings.json')
views = []

def scene_view(name):
    path = base / (name + '.serp')
    path.write_bytes(archive.read('BUG4/scenes/' + path.name))
    scene = Scene()
    load_scene(scene, str(path))
    vp = viewport.Viewport(scene, SelectionManager(scene))
    views.append(vp)
    vp.resize(900,600)
    for o in scene.visible_objects():
        _ = o.mesh
    vp._refresh_camera_bounds()
    print(name, len(scene.visible_objects()), 'objects', flush=True)
    return vp

def wheel(vp, delta, count, x=450, y=300):
    p = QPointF(x,y)
    ev = QWheelEvent(p,p,QPoint(),QPoint(0,delta),Qt.MouseButton.NoButton,
                     Qt.KeyboardModifier.NoModifier,Qt.ScrollPhase.ScrollUpdate,False)
    for _ in range(count):
        QApplication.sendEvent(vp,ev)

vp = scene_view('city-block')
cam = vp.camera
cam.azimuth = -math.pi/2
cam.elevation = 0.
for x in (45.,58.):
    for count in (10,20,40,80):
        cam.restore(dict(azimuth=-math.pi/2,elevation=0.,distance=20.,target=[x,-25.,1.7]))
        start = cam.position
        wheel(vp,120,count)
        mid = cam.position
        wheel(vp,-120,count)
        err = np.linalg.norm(cam.position-start)
        print('open' if x == 45 else 'building', count, 'forward %.9f back %.9f error %.12g' % (mid[1]-start[1],mid[1]-cam.position[1],err), flush=True)
        assert err < 1e-7
        assert abs(cam.distance-20.) < 1e-7
        if x == 45 and count == 40:
            first = mid[1]-start[1]
        if x == 45 and count == 80:
            second = mid[1]-start[1]-first
            print('second forty %.9f m' % second, flush=True)
            assert second > 5.
cam.restore(dict(target=[45.,-25.,1.7], distance=20.*.88**100,
                 azimuth=math.radians(-167.0053832080835), elevation=math.radians(-76.44317747070458)))
near, far = cam.clip_planes()
print('stalled roof near %.9f far %.3f' % (near, far), flush=True)
assert .01 < near < 1.7 and far>200
goal = np.array([4.5,4.5,0.])
direction = np.array([math.sqrt(3)/4,-.75,.5])
cases = [(0,90,goal+(0,0,20)),(-60,30,goal+(0,0,20)),(-60,30,goal+20*direction),
         (0,90,goal),(-60,30,goal),(0,90,goal+(0,0,-5)),(-60,30,goal+(0,0,-5)),
         (0,90,goal+(0,0,20))]
arms = []
for name in ('zoom-circles','zoom-circles-floor'):
    vp = scene_view(name)
    cam = vp.camera
    for grid in (False,True):
        vp.set_grid_visible(grid)
        for idx, (az,el,target) in enumerate(cases):
            cam.restore(dict(target=target.tolist(),distance=80.,azimuth=math.radians(az),
                             elevation=math.radians(el),projection='parallel' if idx==7 else 'perspective'))
            x,y,_ = cam.project([goal],900,600)[0]
            wheel(vp,120,32,x,y)
            x1,y1,z1 = cam.project([goal],900,600)[0]
            assert z1>0 and np.hypot(x1-x,y1-y)<1e-5
            with patch.object(viewport,'GL',Mock()), patch.object(vp,'_preview',Mock()) as buf, patch.object(vp,'_line_width'), patch.object(vp,'_set_line_uniforms'):
                vp._draw_point_markers(cam.proj_matrix(900,600) @ cam.view_matrix(),
                                       [goal],(1,0,0,1),False)
                pts = buf.update.call_args.args[0]
            ends = cam.project(pts,900,600)[:,:2]
            arms.append(float(np.linalg.norm(ends-(x,y),axis=1).max()))
print(len(arms), 'projected marker cases, smallest half-arm %.3f pixels' % min(arms),flush=True)
assert len(arms)==32 and min(arms)>4
print('BUG4 checks passed',flush=True)

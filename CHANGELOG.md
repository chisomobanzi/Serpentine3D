# Changelog

## Unreleased

### Changed

- **The Windows installer is signed**, with a certificate from SignPath
  Foundation, so Windows shows a verified publisher instead of an unknown one.
  Every signature is approved by hand; the
  [code signing policy](docs/code-signing-policy.md) says what is signed and
  by whom.

## 0.18.0 (2026-12-31)

### Added

- **Split a mesh into parts** with `meshparts` (#270). Each closed part keeps
  its cavities and nearby fragments. Set a minimum size to group smaller
  pieces with the part around them, or use `splitdisjointmesh` to get every
  disconnected piece separately.
- **Run Serpentine3D on Windows x86-64 without installing it** (#275).
  Extract the portable ZIP and run `serp3d.exe` to use Vulkan, or launch
  `launch-with-direct3d.cmd` for Direct3D 12.
- **Build native Windows ARM64 packages** as a portable ZIP or a standalone
  executable with the [ARM64 build instructions](packaging/windows/arm64-portable.md)
  (#276).

### Changed

- **`meshtobrep` rebuilds editable solids from closed meshes** (#184, #270).
  It recognises straight extrusions with round holes and slots, merges flat
  faces, and keeps parts it cannot rebuild as meshes. Choose `Method=Faceted`
  for the previous conversion with one face per triangle.
- **Rendered mode** adds ambient occlusion and soft contact shadows to the
  viewport and exported images. Broader reflections and softer outlines help
  show where surfaces curve and meet (#268).
- The website and documentation now live at [serpentine3d.com](https://serpentine3d.com/).
  Old GitHub Pages bookmarks redirect there (#269).
- Support the OCP 8 bindings while keeping the packaged kernel on Open CASCADE
  7.9 (#271).

### Fixed

- **Perspective wheel navigation** keeps moving through open space. Reversing
  the wheel takes you back along the same path. Zooming near geometry is
  smoother, and markers stay visible over filled floors (#277, #278).
- Fixed a crash in `Patch` on Windows ARM64 with a rebuilt Open CASCADE
  library (#274).
- Fixed translucent triangles with the Zink renderer. Portable Windows builds
  keep the selected renderer across restarts, and the current session stays
  open if a restart fails (#275, #276).

## 0.17.1 (2026-12-17)

### Fixed

- **Rhino files open and save again when the Windows installer updates an
  earlier version** (#261). The installer only added and replaced files, so
  0.17.0 installed over 0.16.1 kept 0.16.1's rhino3dm 8 next to its own
  rhino3dm 9; Python loads 8's file first, and every .3dm failed with
  "'Layer' object has no attribute 'IsVisible'". A new install was fine.
  The installer now clears the last version's files before it installs.
  The Windows build also checks its self-test now: it used to go on without
  waiting for it, whatever it said. And before an installer can ship, the
  build installs the last release, puts the new one over it and self-tests
  the result.

## 0.17.0 (2026-12-17)

### Added

- **File managers on Linux show a .serp by its picture** (#257). Making
  Serpentine3D the default app for .serp files now also registers a
  thumbnailer, which Dolphin (KDE Frameworks 6.6 or later), Nautilus and
  Thunar use to show the model's thumbnail in place of the app's icon. If
  you already made it the default, the next launch adds the thumbnailer;
  `packaging/install-desktop.sh` installs it too. Dolphin looks for
  thumbnailers when it starts, so restart it once after that; and check
  that "Serpentine3D 3D model" is ticked under Configure Dolphin →
  Interface → Previews.
- **A .3dm saved here carries a preview picture** (#257), as one saved in
  Rhino does: Rhino shows it in its Open dialog, and where Rhino is
  installed, Windows Explorer and Finder show it as the file's thumbnail.
  On Linux the same registration as for .serp files lets Dolphin, Nautilus
  and Thunar show it, and the preview in any .3dm Rhino saved. It gives
  .3dm a file type only where nothing else has one, so Rhino run under
  Wine keeps opening its files.

### Fixed

- **Saving from the File menu puts a thumbnail in the .serp.** Only the
  typed `save` command used to; File → Save, Save As, the save offered on
  closing and Export to .serp left it out, so most files had none. Files
  saved before this show the app's icon until they are saved again.

### Changed

- **Rhino files are read and written with rhino3dm 9** (#261), which has
  one build for every Python from 3.12 on, where 8 needs a new one for each.
  9 renamed much of what the reader used, and changed a few things without
  renaming them (a trim's direction, a leader's points, a detail's frame),
  so the reader and writer were ported and checked against real Rhino 5, 7
  and 8 files. Nothing should look different.

## 0.16.1 (2026-12-14)

### Fixed

- **Rhino files open again in the Windows and macOS installers** (#256).
  Those of 0.15.0 and 0.16.0 were built against rhino3dm 9.2.0, which came
  out the day before 0.15.0 and is a rewrite of the API the .3dm reader is
  written against, so every .3dm failed with "'ObjectAttributes' object has
  no attribute 'ActiveSpace'" and none could be saved. rhino3dm is now held
  below 9, both installers are built from the versions uv.lock pins (as the
  AppImages already were), and the selftest each build runs on its bundle
  now writes a .3dm and reads it back, so a reader that cannot open one
  stops the build. An install from PyPI had the same problem and is put
  right the same way.

## 0.16.0 (2026-12-13)

### Added

- **Smart guides.** While a command wants a point, rest on a snap for a
  moment and it becomes a tracked point. The cursor then lines up with it
  along the construction plane's X and Y, and with the last point you
  picked, on a dashed guide in the axis's colour. Where two guides cross is
  a snap, the corner nothing in the model marks, and so is where a guide
  meets a curve. A tracked end carries the line on past itself, and resting
  on an edge offers its direction from the last point to draw parallel or
  square to it. A label by the cursor names what it is on, for every object
  snap too. A tap of Ctrl (⌘ on a Mac) tracks the spot under the cursor at
  once, and a double tap clears them all (the Ctrl tap is felixhudson's,
  from #156). Tab, Ortho and the Ctrl+click elevator stop level with a
  tracked point, so a height can match a corner. A number typed on a tracked point's guide is measured from that
  point, so a line can start 20 past a corner. Hold Alt for a click free of
  snaps and guides. Object snaps always win over a guide. They work on
  sheets too: in paper millimetres on the page, to line a note or a
  dimension up with a detail's corner, and in the model inside a detail.
  The Guides button beside Gumball on the bar under the command line
  turns them off and on, as do *Toggle Smart Guides* on the Drafting menu
  and `smarttrack`, and Settings › Object Snaps sets the rest time, angle
  steps and which guides are offered.
- **A SpaceMouse works on Windows** (#178). Until now Serpentine3D found a
  3Dconnexion device only through spacenavd or `/dev/input`, both Linux, so
  on Windows it did nothing. With 3Dconnexion's 3DxWare driver installed,
  motion now comes from its SDK; without it, the device is read straight
  from Windows' own HID stack, so it works with no vendor driver at all.
  The `spacemouse` command says which way it is connected, and calibration
  (*Settings → Mouse → Calibrate…*) works with both.
- **More ways to install.** On Windows, `winget install
  ChisomoBanzi.Serpentine3D` installs the same build as the download (the
  winget package follows each release, sometimes a day or two behind). And
  each release is now published to PyPI too, so `pipx install serpentine3d`
  installs the app and its `serp3d-batch` and `serp3d-mcp` commands on any
  platform with Python 3.10 or newer.

### Fixed

- **`serp3d --help` prints its options** instead of opening the app.
  `serp3d-batch --help` shows its usage rather than looking for a script
  called "--help", and `serp3d-mcp --help` explains how to connect a client
  rather than starting the server and waiting on the terminal.

## 0.15.0 (2026-12-11)

### Added

- **Sub-D modelling** (#75): smooth, organic shapes made by pushing a
  polygon cage around, as in Rhino. A Sub-D draws as its smooth
  Catmull-Clark surface with its cage edges traced on it, and Tab shows it
  as its cage instead. Make one with `SubDBox`, `SubDSphere`,
  `SubDCylinder`, `SubDCone`, `SubDTorus` or `SubDPlane`, or turn a mesh, a
  solid made of polygons or a NURBS surface into one with `ToSubD`.
  Ctrl+Shift-click a face, edge or vertex and the gumball moves, turns and
  scales the cage under it, as do `Move`, `Rotate` and `Scale`; Ctrl+drag
  extrudes a face. `MultiPipe` wraps curves in smooth tubes, joined into one Sub-D
  where the curves meet. `Crease` makes edges
  hard or, given a number, softly sharp, and `RemoveCrease` smooths them
  again. To model with it there are `ExtrudeSubD`, `InsertEdge` (an edge
  loop), `Bevel` (edges into strips, for tighter corners), `Bridge` (a
  tube from one face to another: a cup's handle),
  `Inset`, `MergeFaces`, `Dissolve`, `Fill`, `Reflect` (a half mirrored
  and welded), `OffsetSubD` (a wall with a rim), `Subdivide` and `Join`,
  and Delete takes out held faces. `ToNURBS` turns a Sub-D into sewn NURBS
  faces, a solid when it is closed: exact wherever the cage is a regular
  grid, and within about a ten-thousandth of its size near the others.
  STEP export, Make2D, the Technical display and sheet details use that
  NURBS form. A Sub-D in a .3dm comes in as a Sub-D, creases and all, and
  goes back out as one (as a mesh in a Rhino 5 or 6 file, which have no
  Sub-D). Its surface is Rhino's own: smooth edges ending at a crease, a
  dart or a corner are weighted by the angle of their sector as Rhino
  weights them, and Rhino's limit points and ours agree. Drawings with a Sub-D are saved as .serp
  version 11, which needs this release to open.

- **The capsule**, one floating control over the views. With nothing
  selected it offers the shapes you make most, and + opens the Library on
  every tool. Select something and it names what you hold ("2 curves") and
  offers the commands that can take it, always in the same order, with ⋯
  for everything else by family. While a command runs it shows that
  command's question, a box with the value Enter would use, its options and
  answers as buttons, and OK or Done. Typing works exactly as before and
  shows in the capsule as you type. A first launch opens with the capsule
  open and no tool strip, so tools start in one place; the welcome screen
  says where the strip is (View › Tools Toolbar). Coming from an earlier
  version you keep the strip you had, and the capsule waits minimised: a
  sliver that opens by itself when a command asks you something, however
  you started it, and goes back once the command is done; click it to open
  it any time. View › Capsule, or a right-click on it, changes that:
  always open, open but shrinking out of the way while you orbit, pan or
  zoom, minimised, or off, and the strip is switched on and off on its
  own. There is one capsule for all the views, at the bottom of them
  together rather than of whichever you work in, so in four views it stays
  put below them all. It sits on the bottom, or on the left, right or top
  edge: drag it there, or choose under Position. On a side it stands
  upright, a column of commands, with the running command's question
  written out in full.
- **Prompts offer your last value**, as in Rhino: fillet at 2.5 once and the
  next fillet offers 2.5, and Enter takes it. Every number a command asks
  for is kept, including a distance you could also drag (extrude, offset,
  fillet and chamfer edges), for as long as the window is open; a sheet's
  text and arrow sizes still come from its annotation style. Where a
  command works out a fresh default, from the size of what you hold, that
  default stands.
- **The Library** replaces the command palette: every tool on one searchable
  sheet, opened with Ctrl+Shift+P, Tools › Library, the capsule's +, or
  Library… at the foot of its ⋯ menu. It opens on what can take what you
  hold, best first, with what you ran lately, what you pinned (Ctrl+D) and
  every family down the side. Each tool shows its name, a line on what it
  does and the shortest word that types it, and a search finds it by any of
  them: "round corner" finds Fillet. The footer says what to type next time.
  Every command now has a description and a readable name, which tooltips
  and messages use too ("Bring to front cancelled.").

- **A SpaceMouse can be calibrated.** If the cap moves the view the wrong
  way, *Settings → Mouse → Calibrate…* (or `spacemouse` then `Calibrate`)
  asks for five plain movements of the cap, each drawn as the puck on its
  base between you and the screen: push it right, pull it up, push it away,
  tilt it away, twist it clockwise. That teaches it what your puck sends.
  Then it asks the one real question, whether the cap flies the camera or
  holds the model, with a box that moves live as you move the cap so you
  can feel the answer (and turn pan, zoom or orbit round) before saving. A
  puck that reports its axes differently from the one the defaults were
  tuned on gets the view it expects. Saving turns off the Invert switches,
  since the choice already decides every direction; `Reset mapping` goes
  back to the defaults, which are unchanged.

- **Moving a blend's point shows its tangent line**, as in Rhino. Hold the
  second control point of a curve that runs on tangent from another curve's
  end, such as a `BlendCrv` made with Tangent, and `Move` draws the line it
  can travel along and keep that tangency, through the point you move from.
  Near the line the cursor snaps onto it and shows a Tan mark; away from it
  the point goes where you put it. Contributed by SlapBackers (#237).

### Changed

- **Raytraced mode ends on a clean image once the view settles.** While
  you orbit, drag or edit, the pane shows the same quick, grainy frames as
  before. Once the view and the model hold still, the render stops after
  128 samples (32 on the processor) and denoises that last frame, so the
  grain clears in one step. On a gold ring with a diamond, on an RTX 5070
  Laptop GPU, the clean image comes about two seconds after you let go;
  before, the image stayed grainy as it went on refining for 12 seconds.
  Moving again goes straight back to the quick frames, and once the image
  is done the graphics card rests. `SERP3D_CYCLES_DENOISE` sets another
  number of samples to stop at, or `off` keeps the raw image as before.
- **Raytraced mode renders cleaner, and a sun in the sky casts its
  shadows.** The Cycles renderer moves to serpcycles 0.2.1, which samples
  the sky by where its light is, instead of finding a bright softbox or the
  sun only by chance. On the studio sky the image carries about a seventh of
  the noise for the same samples, each sample taking about a fifth longer;
  under an outdoor sky the sun now lights the model and casts shadows rather
  than scattering bright specks. Where 0.2.0 is installed, picking Raytraced
  offers the new download once (92 MB on Linux, 84 MB on Windows) and
  replaces it.

### Fixed

- **A graphics driver without depth clamp draws** (#224). On a phone with a
  Mali GPU in Tiny Computer, Serpentine3D opened only with the OpenGL
  version forced up (`MESA_GL_VERSION_OVERRIDE`), and then every viewport
  stayed black: the driver claimed an OpenGL it does not wholly have and
  refused depth clamp, which every frame used. The viewports now check for
  it and draw without it. On such a driver a Top or Front view can lose the
  grid when the model sits far above or in front of it.

## 0.14.1 (2026-12-06)

### Added

- **SelClosedCrv, SelOpenCrv and SelColor**, as in Rhino (#218, thanks
  LCmaster): `SelClosedCrv` and `SelOpenCrv` select the closed or the open
  curves, leaving out text and block instances. A curve made of several
  pieces, such as an offset to both sides, is closed only when every piece
  is. `SelColor` selects everything the same colour as the objects you pick,
  whether that colour is their own or their layer's.
- **Rounded rectangles**, as in Rhino (#216, thanks LCmaster): `Rectangle`
  has a `Rounded` option, corner to corner, from the center or with 3Point.
  After the rectangle it asks for the corner radius and shows the result as
  you move; a radius of 0 keeps the corners sharp. The option stays on for
  the next rectangle until you turn it off.
- **The Tools toolbar can be dragged wider**, into two to six columns
  (#189, thanks LCmaster). Drag its right edge and it snaps to whole
  columns, each group's tools running left to right. One column stays
  the default, and the width you choose is kept for the next session.

### Fixed

- **More SketchUp files open, in their own colours.** The SketchUp reader
  moves to OpenSKP 1.8, which reads SketchUp 2019 and 2020 models whose tags
  have a line style, no longer loses the top level of a SketchUp 2016 model
  with a dimension attached to a point, and reads some older files that
  failed before. In files from SketchUp 2021 and later, a group or component
  with no paint of its own takes the paint inside it, where before it came
  in the colour of one of the file's tags. Contributed by iamahsanmehmood
  (#231).
- **Zooming in close no longer leaves the app busy, or running after it
  closes** (#232). A settled view meshes the surfaces it is zoomed in on
  more finely, and when the wheel turned again before that was done, the
  old work still ran to its end: notch after notch of it piled up, the
  view stuttered, and a closed window stayed in the task list for up to a
  minute. Work a newer view has replaced now stops, and closing a window
  stops all of it. Some B-spline faces also meshed to four times the
  triangles each object is allowed, once the eye came close; the limit
  now holds to what the faces really come to.

## 0.14.0 (2026-12-03)

### Added

- **Raytraced display mode**: a live path-traced view of the model, powered
  by Blender's Cycles. Cycles is a separate download (92 MB on Linux, 84 MB
  on Windows, both on x86-64 for now), offered the first time you pick the
  mode, and renders on an NVIDIA card from the GTX 10 series onwards or on
  the processor. A download that stops picks up where it left off, and only
  the exact build this version expects (checked by SHA-256) is ever
  unpacked. On macOS and ARM Linux the mode says plainly that it isn't
  there yet. Not yet: parallel views (Top, Front and the rest) render in
  perspective, a selected object isn't highlighted, though its gumball
  shows, and glass resting on the floor renders black where the floor
  shows through it.
- Material presets for jewellery and product shots: Gold, Rose gold, White
  gold, Platinum, Silver, Copper, Diamond, Sapphire, Ruby, Emerald and
  Ceramic join Matte, Plastic, Metal and Glass, and raytraced mode renders
  glass and gems as clear stones that bend the light.
- Raytraced mode lights the model with a studio sky that comes with the
  Cycles download (Studio Small 09 from Poly Haven, CC0), sits it in the
  pane's own background with its shadow on an unseen floor, and finishes
  the image with AgX. Environment variables choose another sky, its
  strength and turn, the look, the backdrop and the render size
  (`SERP3D_CYCLES_HDRI`, `..._HDRI_STRENGTH`, `..._HDRI_ROTATION`,
  `..._LOOK`, `..._BACKDROP`, `..._SCALE`); a sky file that is not there
  is passed over rather than rendered magenta.
- Raytraced mode opens on the meshes the viewport already drew, and
  `SERP3D_CYCLES_MESH=fine` meshes curved surfaces finer for a final render,
  so their silhouettes show no facets.
- Raytraced mode follows a gumball drag, a move, rotate or scale, a new
  material and hiding or showing as they happen, instead of waiting for the
  edit to stop and starting the render again, and an orbit keeps showing
  frames.
- `render` saves a finished Cycles image of the active view as a PNG: the
  pane's size or a multiple of it, as many samples as you ask, denoised once
  at the end. Scripts and the bridge render through `SerpApi.render` and,
  headless, `Document.render`. `render` used to be another name for
  `rendered`, the display mode.
- **Anaglyph stereo, for red/cyan 3D glasses** (#132). `Stereo` (or
  *Anaglyph Stereo* in the View menu or a pane's own menu) draws the pane
  once per eye and lays the two over each other, red for the left eye. The
  eyes look the same way with their frustums shifted, so the target sits on
  the screen, nearer parts come out of it and nothing gains a vertical
  offset; parallel views work too. `Stereo Separation` sets how far apart
  the eyes stand, as a percentage of the distance to the target (3% to
  start), and `Stereo Colours` picks Dubois (the default, least ghosting),
  HalfColour, Colour or Grey. Both are kept between sessions; the lens is
  `Camera Lens`. It is drawn in software from the ordinary frame, so any
  graphics card that runs Serpentine can show it. Technical display stays
  flat.
- **The lens and sensor are kept between sessions** (#132). The last ones
  `Camera Lens` and `Camera Sensor` set are what every pane opens with, and
  a pane still opens showing as much as it always did, so a long lens
  doesn't start the app zoomed in.
- **A View card at the foot of Properties** for the pane you last clicked:
  its display mode, drawn as you would see it, and the view it looks from
  (and for Isometric, which corner, also typed as `Isometric BackLeft` and
  the like), and under More the rest: analysis,
  isocurves and edges, where the camera stands and what it looks at as
  numbers you can type over, drawing plane and grid, the lens and sensor
  (for Perspective, the one view with a lens), frame guide and red/cyan
  stereo. It sits at the foot under a line you can drag,
  and its header folds it to one line saying what the pane is set to; it
  stays as you left it whether or not anything is selected. With nothing
  selected Properties no longer shows greyed-out fields. It changes the
  pane without ending the command you are in, and replaces the Display
  settings window the pane menu used to open. Each pane's title now gives
  its lens, and says when it is in stereo.
- **CopyToLayer**, as in Rhino (#217, thanks LCmaster): `CopyToLayer` puts
  copies of the selection on a layer, made if missing, and leaves the
  originals where they are and selected. A layer's right-click menu offers
  the same as "Copy N objects to <layer>", beside Move.
- **Distribute**, as in Rhino (#222, thanks LCmaster): `Distribute` spaces
  three or more objects evenly along the construction plane's X, Y or Z axis
  or a direction you pick, with equal gaps between them or equal distances
  between their centres (`Mode=Gap/Centers`). A group moves as one, and each
  object is measured by its own extent, however it is turned.
- **Align**, as in Rhino (#220, thanks LCmaster): `Align` lines up the
  selection's left, right, top or bottom edges in the construction plane,
  centres it in a row (`HorizCenter`) or a column (`VertCenter`), or on one
  point (`Concentric`), against the selection's own extent or a point you
  pick. A group moves as one, and the preview shows where everything lands.
- **Pyramid**, as in Rhino (#219, thanks LCmaster): `Pyramid` makes a solid
  on a regular base of any number of sides (`NumSides`), with its corners or
  the midpoints of its sides on the circle you draw (`Mode=Inscribed/
  Circumscribed`), or on one edge you draw (`Edge`, with `Flip`). Its apex
  stands straight up from the construction plane or below it, picked or typed.

### Fixed

- **Opens on Android in Tiny Computer with Turnip acceleration** (#224).
  With "Turnip + Zink" graphics on, the Linux ARM build crashed as its
  first window came up: Mesa's Zink driver crashes when it shows a
  multisampled window, and every window was. Only the 3D views ask for
  antialiasing now, so they look as they did.
- **The Linux AppImages open a window where Qt's X11 libraries are
  missing.** Qt 6.5 and later need libxcb-cursor and a few other small
  X11 libraries that minimal installs and containers often lack (found
  with #224), and without them the app ran with no window at all. The
  AppImages now carry copies, used only where the system has none.
  When no window can open, over SSH with no display say, the app stops
  and says why instead of running unseen.
- **An OpenGL too old to draw with is named, not a wall of tracebacks.**
  With Virgl acceleration in an Android Linux container such as Tiny
  Computer, the graphics driver offers OpenGL 2.1 (found with #224). The
  app quit after hundreds of lines of errors that never mentioned
  OpenGL. Now a driver that refuses the viewport's shaders gets a message
  saying it needs OpenGL 3.3, what the system has, and what to switch to.
- **A copy is what it was copied from.** Copy, Copy=Yes on Rotate, Scale,
  Mirror and Orient, the arrays and CopyToLayer kept a copy's colour and
  material but dropped its linetype and draw order, its name, a clipping
  plane's role and a block instance's block. They keep them now, and a
  name ending in a number is numbered on ("Bolt 03" to "Bolt 04"). A copy
  also joined its original's group, so clicking the original picked its
  copies up as well; copies of a group now make a group of their own, one
  per copy. Pieces from Split, Explode and Trim keep the linetype and draw
  order too.
- **The delete key on a Mac deletes what is selected** (#210). That key
  is Backspace to Qt, and only the Delete key (fn+delete there) deleted
  anything, so Mac users had to type `delete`. Backspace now deletes too,
  on every system, as in Rhino: from a viewport, or from an empty command
  line as Delete does. With text typed it still edits the text, and while
  you type a distance into a gumball drag it takes back a digit. Settings
  saved before get the key as well, unless Backspace was bound to
  something else. Contributed by SlapBackers (#211).

## 0.13.3 (2026-12-01)

### Added

- **Sums and mixed units wherever a number is typed.** A length, point,
  angle or count takes `+ - * /`, brackets, `pi` and `sqrt()`, and a length
  mixes units: `25/2`, `2cm+5mm`, `3'6"+2"`, `10+5,20/2`, `20/2<90/2`.
- **Options typed as `name=value`, and remembered.** At a prompt with
  options, `r=4/2`, `t=No` or `BothSides=Yes` sets one in a step, names and
  values shortened as far as they stay clear, and at a radius prompt `d=20`
  or `r=2cm+5mm` answers it. An option opens on the value it was last left
  on, Diameter or Radius included, for as long as the window (or a script's
  Document) runs; Move and Copy's Vertical still opens on No. Clicking a
  number option's chip, such as Fillet's Radius or Curve's Degree, puts
  `Radius=2` in the command line with the number ready to type over.
  Contributed by LCmaster (#194).
- **Offset both ways, with the ends closed.** Offset's BothSides makes a
  curve on each side at once, and Cap closes the ends of an open curve's
  offset with a line (Flat) or a half circle (Round), so a centreline
  becomes a wall outline or a slot in one step. A single straight line
  offsets now too, on any construction plane. Contributed by LCmaster
  (#206).
- **Copy=Yes on Rotate, Scale and Orient.** Rotate, Rotate3D, Scale,
  Scale1D, Scale2D, ScaleNU, Orient and Orient3Pt take `Copy=Yes` at any
  prompt: the original stays where it was and the transformed copy is
  selected, on a sheet too for Rotate and Scale. Copy opens on No every
  time, as Move's Vertical does, and isn't offered for a held face or edge,
  which is turned or scaled where it is. Contributed by LCmaster (#205).
- **Chamfer inside a polyline, and every corner at once.** Chamfer bevels
  a corner between two segments of one polyline or rectangle, picked by
  clicking each side of it, with one distance or two (`2,4`); Trim=No adds
  the bevel and leaves the curves as they were. `chamfercorners` bevels
  every corner of a polyline in one go. Chamfer has a button beside Fillet,
  and a solid or a held edge given to it is chamfered as ChamferEdge would.
  Contributed by LCmaster (#204).
- **Polygon.** `polygon` (`pg`) draws a regular polygon from its centre,
  to a corner (Inscribed) or to the middle of a side (Circumscribed), from
  one side's two ends (Edge), or as a star with a second radius (Star).
  NumSides opens on the count last used, and it draws on any construction
  plane and on sheets. It has a button beside Rectangle. Contributed by
  LCmaster (#203).
- **A Linux AppImage for 64-bit ARM** (#144, #177):
  `Serpentine3D-aarch64.AppImage`, for ARM computers running Ubuntu 24.04,
  Debian 13, Fedora 40 or newer (Qt for Python's ARM build needs glibc
  2.39), E57 point clouds included. The update check offers the AppImage
  built for your machine, so neither kind is pointed at the other's.

### Changed

- **Mirror asks about the original with its Copy option.** `Copy=Yes`
  (the default) keeps the original, `Copy=No` mirrors in place, and it is
  set while picking, so the mirror line finishes the command instead of a
  "Keep original?" question after it. A script that still answers that
  question gets an unused-input error after the mirror is made (#205).

### Fixed

- **Chamfer between two curves keeps the sides you clicked.** Lines that
  stop short of their corner are carried to it first, as Fillet does, and
  crossing lines keep the arms clicked instead of their far ends as well
  (#204).
- **Show leaves what was selected selected** (#199). Hiding something to
  get at what is behind it, picking that, then running `show` is how you
  find one curve in a big model, but `show` let go of the pick, as every
  command that changes the model does when it ends. It now hands back what
  was selected when it ran. Contributed by SlapBackers (#200).
- **Unlock, Unisolate and ShowInDetail leave what was selected selected
  too, and all four keep a held face or edge.** Locking what is in the way,
  isolating a few objects or hiding some in a detail, then picking one and
  bringing the rest back let go of the pick the same way, and `show` still
  let go of a face or edge held on its own. `unlockall` (`unlock`),
  `unisolate`, `showindetail` and `show` now hand back whatever was
  selected or held when they ran.

## 0.13.2 (2026-11-30)

### Added

- **A Gumball switch on the bar under the command line**, beside Grid and
  Ortho. The Gumball could only be turned off and on with the `gumball`
  command; the button shows whether it is on, switches it in every pane,
  keeps its alignment, and follows the command. Contributed by LCmaster
  (#190).

### Changed

- **The Windows installer opens with a page on what Serpentine3D sends
  anywhere** (the update check, and the assistant once you set it up) and
  how to turn the update check off.
- **Fillet rounds a corner inside a rectangle or polyline.** A rectangle,
  a star or a joined polyline is one curve, so clicking two of its sides
  picked the same curve twice, and Fillet stopped at "A curve cannot be
  filleted with itself" until the shape was exploded. Clicking two sides
  that meet now rounds that corner in place and keeps the curve whole
  (closed if it was), one corner after another; with Trim=No only the arc
  is added. Two sides that don't meet say so. Contributed by LCmaster
  (#192).
- **A typed size holds while you aim and click.** A length typed at a
  point prompt (`20`, `20mm`, `2in`, `3'6"`) showed in the preview only
  until the mouse moved, and a click in a viewport took the cursor's
  distance instead. Now the preview, the rubber band and its readout keep
  the typed size while the cursor aims it, and a click commits it, as
  Enter does: a radius, a line's length, a rectangle's first side or
  width, a height. Every prompt that asks for a radius also takes
  Diameter, and Radius again. Contributed by LCmaster (#191).

### Fixed

- **A curved surface's isocurves are drawn whole** (#168). They were
  broken into dashes wherever the surface dipped away from the eye, as a
  Sweep2 surface does seen from above: the flat triangles a surface is
  shaded with stand in front of the exact surface there, and hid the line
  everywhere but near their corners. Each isocurve point now also knows
  where the triangle under it is, and is drawn at whichever is nearer the
  eye, so the line keeps the surface's shape and is never hidden by its
  own face.
- **A curved surface stays smooth, seen whole or zoomed in (#168).** A
  surface is drawn from a mesh made once, at 0.2% of its object's size, so
  its shaded outline was a polygon a pixel or more off the curve, with
  corners you could see even seen whole. A view that has stopped moving
  now meshes the faces it is looking at again, finely enough that none
  strays more than half a pixel, and lets them go when you zoom back out.
  Only faces that would look different are redone: a flat face with
  straight edges never is, nor a small round already meshed finer than it
  needs. Only that view pays for it; the other views, exports and prints
  keep the mesh they had.
- **A face pushed on a surface stays on it** (#176). Push/pull adds to a
  solid or carves into it, and a surface has no inside: pushing a face in
  carved away the face itself, so three flat surfaces joined into one lost
  the face held on the Gumball, and pulling one out failed. On a surface
  the face is now carried out on new walls either way, and the rest of
  the surface is left as it was, from the Gumball's extrusion square and
  from `pushpull`.
- **The Gumball's arrows move a face on a surface, and the faces beside
  it follow** (#176). Where the faces beside a held face could not stretch
  to meet it (any surface, or a flat face next to the one held), the
  arrow fell back to push/pull and built walls, just as the extrusion
  square does. Now the face's corners move and every face sharing one
  is rebuilt through where they went, the way a mesh modeller moves a
  face: flat if it can be, and on a surface a quad that cannot stay flat
  twists through its four corners. A held edge, and faces and edges held
  together, move the same way on a surface, and sliding a face along
  itself now works there too. A solid's faces all stay flat, and moves a
  solid refused before it still refuses.
- **A flat face made by Edge Surface moves like any flat face** (#176).
  Edge Surface makes a triangle as a freeform patch with one side shrunk
  to a point, so a flat one counted as curved: the Gumball gave it only
  the offset arrow, and the offset refuses such a face. Now a face is
  flat by where it lies. A flat freeform face is rebuilt as a plane over
  the same outline when it is pushed, pulled, slid, tilted or tapered,
  and the Gumball holds it as flat, with every handle a flat face has.
- **Enter in a viewport answers the running command** (#187). Picking
  objects is clicking in a viewport, which gives it the keyboard, and the
  Enter that should end the picking was dropped there: Move, Copy, Rotate
  and the rest kept asking for objects until you clicked back into the
  command line or right-clicked. Enter now answers the prompt wherever it
  is pressed, with anything typed in the command line, as it does there.
  Contributed by SlapBackers (#188).
- **Fillet rounds the corner it is asked for, and leaves nothing behind.**
  Two curves that meet at both ends, such as a half circle and its
  diameter, as one curve or two, were rounded at whichever end the fillet
  came to first, often the far one, and the shape came out open and torn
  while the command said it had filleted it. A radius as long as a side
  used the side up but left a zero-length piece of it in the curve.

## 0.13.1 (2026-11-17)

### Added

- **A Rhino file's layout pages come in as sheets.** Each page becomes a
  sheet named after it, on the paper it was set up on, with its notes,
  linework, leaders, hatches, dimensions and blocks, and detail views
  looking where Rhino's do at the same scale. Title-block fields for the
  page name and the document's text are filled in. Until now everything
  on a layout page was dropped into the model at paper coordinates: a
  film set of 379 model objects came in as more than 10,000.

### Fixed

- **Top, Front, Perspective and the other views turn the detail you are
  in** (#131). On a sheet they used to turn the model's camera, which the
  sheet hides, so they seemed to do nothing. Typed, chosen from the pane's
  menu or pressed as F1 to F5, a view now turns the detail you are inside,
  or the one detail picked on the sheet, as one undo step. The pane's menu
  ticks that detail's view, and greys the views out when there is no
  detail to turn or it is locked. A locked detail keeps its view and says
  so. Details can be Isometric too, when placed and in Properties.
- **Locking a detail locks its view, not its frame** (#130). A locked
  detail keeps its camera and scale through panning, zooming, named views
  and `detailscale`, and its frame now moves, resizes, scales, turns and
  mirrors like any other, as in Rhino. Cropping a locked detail by a corner
  shows more or less of the model without shifting what is drawn, so notes
  beside it still point at the right place. The lock is a box in the
  detail's Properties as well as the `detaillock` command, and a locked
  detail's View and Scale are greyed there.
- **A detail's corners snap** (#129). Dragging a corner grip, or dragging
  anything on a sheet, now lands on object snaps the way a picked point
  does, with the same snap marker, so a frame can be lined up with
  another or with the page exactly. A dragged item is grabbed by the snap
  under the press, so its end can be dropped on a corner. Scale, Scale1D,
  Scale2D, Move, Copy, Rotate and Mirror on a picked sheet item take their
  points on the paper throughout: a click inside a frame no longer steps
  into the detail and hands the command a point in the model, so a
  frame's corners can be the base and reference points.
- **Lock works on sheets.** `lock` (Ctrl+L) on anything picked on a sheet
  (a detail frame, paper geometry, a note, a dimension, a leader or a
  hatch) used to sit at a model "Select objects" prompt no click on paper
  could answer, and nothing on a sheet could be locked at all. Now a
  locked sheet item is still drawn and snapped to, but a click or a band
  passes over it to whatever is underneath, as in the model and in Rhino.
  It is drawn faded on screen and prints as before. `lockother` locks the
  rest of the sheet, and `unlockall` unlocks the model and every sheet. A
  detail's frame lock is separate from its view lock, whose label now
  reads `[view locked]`; a locked detail can still be double-clicked into.
- **Curves and edges are drawn smooth (#168).** A curve is drawn as short
  straight pieces, and each could turn 14 degrees from the next, so a gentle
  curve showed its corners once zoomed in. Now each turns at most 1 degree:
  a 60 mm curve goes from 9 pieces to 75, a circle from 30 to 360. The curve
  itself was always exact; only its picture changes. A 48,000-edge model
  draws 173,000 pieces instead of 67,000 and takes no longer to open.
- **The first save after opening a big Rhino file is four times faster.**
  Meshes on hidden layers are read when something first needs them, a
  save included, and rhino3dm hands a mesh over a vertex at a time: a film
  set's 13 million hidden vertices took two minutes to save. They are now
  read from the file in one go, exactly as before, and the save takes 30
  seconds.
- **A see-through object no longer slows the whole view down.** One
  object with an opacity sent every other object in the frame back to
  being drawn one at a time, so the draw-call sharing of 0.12.5 never
  started. Opaque objects now share draw calls as usual and the
  see-through ones are drawn after them, back to front. A 522 MB film set
  with one see-through surface among ten thousand objects went from 136
  ms a frame to 88 ms on an RTX 5070, and lines that run past the
  surface are no longer darkened by meshes drawn over them out of turn.
- **A dimension inside a scaled block says what the block says.** A Rhino
  or DXF block placed at 1/25 or at 2 showed its dimensions at 1/25 or
  twice their value; Rhino and AutoCAD show the block's own measurement,
  and so does Serpentine3D now.
- **Rhino's alternate units come in under a number that still measures.**
  A dimension written as 910 with [2'-11 3/4"] below it came in as fixed
  typed text, so its number never followed an edit. Now 910 measures and
  the bracketed units stay until the measurement changes, when they would
  no longer be true. A drawing with one needs 0.13.1 to open; 0.13.0
  would fail partway through reading it.

## 0.13.0 (2026-11-15)

### Added

- **A DXF comes in looking as it was drawn.** Each layer brings its
  colour, its lineweight as a print width, its linetype and whether it
  is on, off, frozen or locked; each object its own colour (true colour
  as well as AutoCAD's index), lineweight and linetype where it overrides
  its layer's; a hatch its colour and background colour. A linetype is
  read by what its name says, so VERDECKT comes in as Hidden and MITTE
  as Center. Until now everything came in grey on bare layers. Contributed
  by Jonas Pedrotti (#123).
- **DXF block references come in.** Each one as the pieces its block is
  made of, where the reference puts them, grouped so a click takes the
  lot, as a Rhino block comes in; blocks inside blocks are opened up
  too. A piece that leaves its look to the block (BYBLOCK, or layer 0)
  takes the reference's colour, lineweight, linetype and layer.
  Contributed by Jonas Pedrotti (#123).
- **DXF text comes in as editable text.** TEXT, MTEXT and a block's
  attribute values keep their words, line breaks, height, font, turn,
  width factor and the point they hang from. Aligned and Fit text runs
  from its first point to its second, and text written backwards or
  upside down stays that way. Wrapping at an MTEXT's frame width and
  inline formatting are not read yet. Contributed by Jonas Pedrotti
  (#123).
- **Linear dimensions in the model.** `dim` on a sheet works as it did; in
  the model it places a dimension on the construction plane: two points,
  then where its line goes. Auto measures along the plane's x or y,
  whichever way the line is pulled out, as Rhino's Dim does; Aligned
  measures between the points. A dimension is one object that measures:
  moved, turned or scaled, its number follows, and mirrored or turned over
  its text still reads. Properties edits its text height, decimal places,
  suffix (set off by a space), arrowheads or ticks, arrow size, and text
  typed over the number, where <> stands for it. A new dimension looks
  like the last one drawn. Drawings with one need 0.13.0 to open.
  Contributed by Jonas Pedrotti (#124).
- **DXF and Rhino dimensions come in as dimensions.** A linear or aligned
  DIMENSION keeps the points it measures, its line, text height, arrows or
  ticks, decimals, suffix, typed text and overall scale, and goes back out
  to DXF as a DIMENSION. A rotated or aligned dimension in a .3dm comes in
  the same way, in its dimension style's look. Both say what they said in
  their file's unit after the drawing is converted to the document's.
  Other DXF dimensions come in as the lines, arrows and text the file
  draws them with, grouped; a filled SOLID, the usual arrowhead, now comes
  in as a solid hatch. Contributed by Jonas Pedrotti (#124).
- **A DXF comes in at its real size.** A file that says its unit
  ($INSUNITS) is converted to the document's, as STEP and Rhino files
  are, and the import says so. Contributed by Jonas Pedrotti (#123).
- **A DXF import says how far it has got,** and can be cancelled,
  which leaves the drawing as it was. Contributed by Jonas Pedrotti
  (#123).
- **Editable text is drawn filled.** Its letters are solid with their
  counters open, and no outline, in the model in every display mode, in
  details on sheets and in PDFs. Picked text shows a dotted frame, and a
  click anywhere inside it picks the text. Contributed by Jonas Pedrotti
  (#142).
- **Text can sit on a background.** A patch of the drawing's own colour
  hides what lies behind it, reaching a margin past the lettering (a
  quarter of its capital height unless changed). Properties sets it for
  model text and sheet notes, and snaps, picking and the frame follow it.
  A drawing that uses one needs 0.13.0 to open. Contributed by Jonas
  Pedrotti (#142).
- **Show the hidden objects you pick.** `show` brings back everything
  hidden at once. As in Rhino, `showselected` (`unhideselected`) puts the
  hidden objects on show while it waits, with everything else stepped
  aside, so what you click is exactly what can come back. The ones you
  pick come back and the rest stay hidden. Escape changes nothing, and
  until you pick, nothing in the drawing has changed.
- **A detail can hide objects of its own.** Inside a detail, as in Rhino,
  `hideindetail` hides the objects you pick in that detail only, and the
  model and every other detail still show them. `showindetail` brings back
  all a detail has hidden, and `showselectedindetail` the ones you pick,
  with them on show while it asks. A detail leaves them out on screen, in
  hidden-line and shaded details alike, and in the PDF and DXF, and they
  stay out when the drawing is opened again. Inside a detail, what it
  hides cannot be picked, and nor, now, can what is on a layer it leaves
  out. A drawing that uses this needs 0.13.0 to open: 0.12.5 would show
  those objects in the detail again and lose the choice on a save.

### Changed

- **One Text command.** `text` places a note on a sheet and editable
  lettering in the model, and the Drafting menu says Text....
  `textobject` and `textcurves` still run it, so scripts and recovered
  sessions from before keep their text. In the text popup Enter finishes
  and Ctrl+Enter starts a new line. Contributed by Jonas Pedrotti (#142).
- **Look at text turns flat text so it reads level,** and Home goes back
  to the view before, as after any other view change. Contributed by
  Jonas Pedrotti (#142).
- **A move, rotate, scale or copy keeps what it moves selected,** while
  you place it and afterwards. Contributed by Jonas Pedrotti (#142).
- **Dragging text is smooth.** A moved, turned or scaled text carries its
  letters along instead of rebuilding them, about 30 ms a step instead of
  225 ms. Contributed by Jonas Pedrotti (#142).

### Fixed

- **Importing a large file no longer holds the window up.** The session
  journal wrote every imported object out as exact geometry, one
  temporary file apiece, while the progress bar was still moving: a DXF
  of twenty thousand lines took minutes. An import is now one journal
  entry, as opening a file is, and replay imports the file again.
  Contributed by Jonas Pedrotti (#123).
- **A DXF's mirrored arcs, circles and polylines land where they were
  drawn, and a filleted polyline keeps its rounds.** These are written in
  their own plane's coordinates, and one AutoCAD mirrored has that plane
  facing down; read as world coordinates every such fillet arc landed
  mirrored, far away from its lines. The arcs inside a polyline (its
  bulges) were left out altogether, so its fillets came in as corners.
  Contributed by Jonas Pedrotti (#123).
- **A DXF export keeps colours and lineweights.** Layer colours were never
  written, and neither were an object's own colour, lineweight and
  linetype, nor a hatch's colour and background. Contributed by Jonas
  Pedrotti (#123).

## 0.12.5 (2026-11-15)

### Fixed

- **Moving a held face with the Gumball no longer closes Serpentine3D**
  (#160). A floor whose hole runs up through a curved roof now moves as a
  push or pull. A face that closes to a point, such as an EdgeSrf
  triangle, is refused instead of crashing. An offset that would scatter
  a shape into pieces is refused, and a holed solid stays a solid instead
  of coming back as a shell.
- **Ctrl+Z while drawing a polyline takes back the last point.** It used
  to end the polyline and undo the object drawn before it, so a slip on
  the fifth point cost all five points and the object behind them. Each
  press takes back one more point; with none left it says so and the
  polyline keeps going. Typing `u` at the prompt does the same, and a
  Rhino-style `!_Undo` shortcut works like plain Ctrl+Z. Contributed by
  felixhudson (#158).
- **Positioning an `array` keeps up with the mouse.** Dragging the spacing of
  a 5 x 5 array of a filleted plate took ten seconds for every mouse move in
  the four-pane layout, and takes about five milliseconds now. The copies
  were built and tessellated from nothing to draw the ghost, once for each
  pane; the ghost is now the object's own mesh repeated at each spacing. Any
  other preview is also tessellated once rather than once a pane. Copies
  past half a million triangles, such as a scan arrayed a few times over,
  are ghosted as the box each one fills, and the panes no longer rebuild
  the ghost on every repaint. Contributed by felixhudson (#155).
- **Thousands of small objects draw ten times faster.** Neighbouring objects
  that look the same now share a draw call: 4,000 chamfered cubes went from
  210 ms a frame to 20 ms in one pane, and 1,000 from 210 ms to 22 ms across
  four. Picked objects, hatches, dashed lines, objects with a material, and
  translucent, clipped or rendered views draw as they did. Those batches
  hold a second copy of the objects' vertices on the graphics card.
  Contributed by felixhudson (#154).

## 0.12.4 (2026-11-08)

### Fixed

- **Snapping and scan picking respect clipping planes.** Geometry cut away
  no longer catches the cursor, including inside a sheet detail. Visible
  curve portions still offer Near snaps, and the cut itself offers Int
  snaps. The clipping tolerance stays the same at survey coordinates.
  Contributed by Jonas Pedrotti (#128).

### Changed

- **Join and Explode keep their results selected and briefly light them
  white.** Explode also keeps objects it cannot split selected beside the
  new pieces, without flashing the unchanged objects. Contributed by Jonas
  Pedrotti (#143).
- **Enter or right-click ends Join with a single picked curve.** Nothing
  changes, instead of the command repeatedly asking for a second object.
  Commands such as Loft still wait for their minimum selection (#143).
- **Join and Explode lead the middle-click popup**, with paired icons.
  The popup keeps its twelve distinct recent commands, staples and command
  palette (#143).

## 0.12.3 (2026-11-03)

### Fixed

- **Shell hollows the solid, open at the face you click (#121).** Shell
  never hollowed anything. Given no face to open, OpenCascade hands back
  the solid moved in by the wall, which is the inside of the shell rather
  than the shell, so `box 0 10 10 10` with a 1 mm wall came back a solid
  8 mm box. Shell now asks for the face to open, as Rhino's does: click
  the solid on that face, and a box clicked on its top comes back a tray.
  Ctrl+Shift-click faces first to open several. The walls meet at sharp
  corners inside, so a star shells to a star, and a solid the kernel
  says it shelled but left whole, such as an arc closed by a flat side,
  is hollowed by cutting its inside out. A solid named at the prompt
  rather than clicked is shelled closed: the same outside, hollow inside.
  Contributed by felixhudson (#136).
- **OffsetSrf keeps a solid's edges sharp (#139).** A box offset outward
  came back with every edge and corner rounded, 26 faces where a box has
  6. The faces now run on until they meet, so a box offsets to a bigger
  box. Where they can't, as where an arc closed by a flat side was
  extruded, the edges are rounded as before rather than the offset
  failing. A filleted box offset inward comes back a solid, where it was
  an open surface. Contributed by felixhudson (#138).
- **Offset keeps a curve's corners sharp (#137).** A rectangle offset
  outward came back with its corners rounded off. The sides now run on
  until they meet, as Rhino's Offset does unless told otherwise, so a
  rectangle offsets to a rectangle, and `filletcorners` rounds them if
  that is what you want. Where a corner can't be made sharp, as where a
  spline meets another piece at an angle or at a corner of a few degrees,
  it is rounded as before, rather than the curve coming back short, open
  or empty. An offset that leaves nothing of the curve, such as a small
  shape offset inward past its middle, now says so instead of adding an
  empty object. Contributed by felixhudson (#140).
- **Checking for updates on startup works on Windows when it is ticked.**
  Ticking the installer's update check did nothing once an earlier
  install had cleared it, as the installer never touched an existing
  settings file again. It now applies the choice either way, and changes
  only that one setting. A release found at startup was announced in a
  status message the next status refresh wiped, often before anyone saw
  it, and now waits in the status bar until it is clicked. Settings has
  an Updates page to turn the check on or off, and to check now.
  Contributed by Jonas Pedrotti (#125).
- **The rubber band and snap markers stay on the cursor at survey
  coordinates.** Thousands of kilometres from the origin, the rubber
  band, the crosses on picked points, the snap marker and a held axis
  were placed on a grid half a metre apart, so a short leg's preview
  vanished and the markers sat up to half a metre off the points they
  marked. Contributed by Jonas Pedrotti (#128).
- **A Ctrl+Shift click on a mesh no longer ends in an error.** It picks a
  face or edge of the mesh, and the gumball then asked for faces of the
  kind a solid has, which a mesh doesn't, so the click ended in an error
  that could take the app down. Contributed by Jonas Pedrotti (#141).

## 0.12.2 (2026-10-26)

### Added

- **Hatch patterns from .pat files (#92).** The industry's hatch patterns
  are stored in .pat files, and `hatchpatterns` (`loadpat`) installs the
  ones in a file, the way a font is installed: acad.pat, acadiso.pat, a
  Revit export or a pattern found online. From then on they are offered
  in every drawing beside the app's own, wherever a pattern is picked,
  for a hatch in the model or on a sheet and for the section hatch of a
  layer or an object. A drawing saves the patterns it uses, so it is
  drawn the same on a computer that never installed them. Every pattern
  list in Properties ends in Load patterns… and Delete patterns…; a load
  keeps what is picked and switches it to the first pattern the file
  brought, and deleting a pattern an open drawing uses leaves the drawing
  its copy. Dashes, gaps and dots are drawn as the file says, dots as
  small filled circles, on screen, on a clipping plane's cap, on a sheet
  and in a PDF. A pattern's spacing is the distance between its rows, so
  a layer changed from Lines to ANSI31 keeps the look it had, whatever
  unit the file was written in. A hatch in the model carries its pattern
  with it, and a DXF export writes the pattern under its own name, Lines
  and Cross where they lie here. A layer may name a pattern there is no
  pattern by yet; its cuts are drawn with lines until there is.
  Contributed by Jonas Pedrotti (#111).
- **A hatch is its fill.** As in Rhino and AutoCAD, a hatch no longer
  draws a line round itself or its holes, in the model, in a detail or on
  a sheet; its edge is the linework it was made from. It still snaps to
  its edge's ends and middles. Contributed by Jonas Pedrotti (#111).
- **A hatch has a colour and a background.** A hatch in the model takes
  its layer's Hatch colour and Hatch background, and its Properties can
  give it its own of either, By layer to begin with. A background fills
  the hatch under its lines, in the model, on a sheet and in the PDF, and
  a click anywhere inside a hatch picks it, as in Rhino. A detail draws
  its hatches under the rest of its linework, each in its colour and at
  its print width. Contributed by Jonas Pedrotti (#114).
- **A few patterns every drawing has.** As in Rhino, one of each basic
  form and none that is another turned or scaled: Lines, Cross and Solid
  as before, and now Dash, Dots, Plus, Squares, Triangles and Brick.
  Contributed by Jonas Pedrotti (#111).
- **Hatches from Rhino and AutoCAD look as they did there (#92).** A
  .3dm's hatches come in with the patterns of the file's own pattern
  table, at their scale and rotation and laid from their base points, and
  a .dxf's with the lines the file writes out, or, where it only names a
  predefined pattern, the one of that name. Checked line for line against
  Rhino's own and against the DXF lines, so a section drawn in either
  comes in looking the same. A pattern that draws like one of the app's
  own becomes that one, and one that only shares a name with one is kept
  apart as, say, "BRICK (dxf)". The patterns come into the drawing's list.
  Contributed by Jonas Pedrotti (#111).
- **A cut's hatch has a background of its own (#91).** Layers, and objects
  with a section style of their own, have a Hatch background: None, a
  darker shade of the object on screen and bare paper on a sheet as
  before, or the layer's colour or one of its own, which fills the cut
  under its hatch on screen and on paper alike. Scripts set it as
  `hatch_background`. Contributed by Jonas Pedrotti (#111).
- **The hatch popup shows the hatch while it is open.** Changing the
  pattern, spacing or angle redraws the hatch it would make, in the model
  and on a sheet, before OK makes it. At the prompt each answer shows the
  same. A solid hatch is ghosted as a fill as strong as any other
  pattern's lines, and Solid on a sheet is the ink of a hatch's lines
  rather than a see-through grey. Contributed by Jonas Pedrotti (#111).
- **A clipping plane can be switched off in some views and not others.**
  Rhino lets a clipping plane choose the views it cuts, and a sheet needs
  it: a plan detail cut at sill height, a section detail cut down the
  middle and an elevation not cut at all, each by its own plane, all from
  one model. A plane still cuts every view to begin with, each model pane
  and each detail on every sheet, and any of them can be switched off.
  The pane's title menu lists the planes that cut it under Clipping
  Planes, a tick each. A plane's Properties lists every view it cuts,
  the panes and then each sheet's details, with Paused above them. A
  detail's Properties lists the planes that cut it. In the view you are
  working in, `disableclippinginview` (`dcv`) and `enableclippinginview`
  (`ecv`) do the same from the command line, and inside a detail they
  mean the detail. A pane keeps its place in the list when it is turned
  to another view, a detail keeps its setting in the file, and a
  duplicated sheet's details are cut the way the originals were.
  `disableclippingplane` still pauses a plane everywhere, and now keeps
  the views it is switched off in for when it resumes; scripts read the
  setting from `scene_info`. Enter on nothing at any of the four
  commands' prompts now means every plane, as the prompts always said,
  rather than cancelling.
- **A picked solid shows where it is cut.** Where a clipping plane cuts a
  solid, its cut line turns gold while the solid is picked, in the model
  and in a detail, where the cut can be all there is to see of it.
  Contributed by Jonas Pedrotti (#114).
- **A hidden-line detail shows its print widths.** On the sheet, each of
  a hidden-line detail's lines is drawn by its print width, as a layer
  that follows its print width is in the model, so a heavy wall reads
  heavy before the sheet is printed. A line with no print width is drawn
  as before. Contributed by Jonas Pedrotti (#114).

### Changed

- **A hidden clipping plane still cuts.** As in Rhino, hiding a clipping
  plane, or turning its layer off, now only puts the plane out of sight:
  it goes on cutting, so a section is kept without the plane in the way,
  and pausing it with `disableclippingplane` or switching it off in a
  view is what stops the cut. Before, a hidden plane stopped cutting. As
  nothing on screen then shows why part of a model is missing, a pane a
  plane cuts says so in its title, "Perspective · Shaded · Cut", and the
  title's menu lists every plane that cuts it, the hidden ones marked
  hidden, with Show Hidden Planes to bring them back in sight. A detail's
  list of planes in Properties names the hidden ones too, and hiding a
  plane that cuts, with `hide`, `isolate`, `layer` or a layer's
  visibility box, says that it still cuts. Only a plane in sight draws
  its arrow. A drawing saved before this opens with the planes it hid
  paused, so it looks as it was saved. Contributed by Jonas Pedrotti
  (#114).

### Fixed

- **A drawing whose hatching 0.12.1 would lose says it needs 0.12.2.**
  0.12.1 opens a newer drawing and keeps only what it knows of its
  hatching. A hatch's own colour or background, a cut's background, a cut
  in any pattern but Lines, Cross or Solid, and the patterns a drawing
  carries went without a word, and a save from there lost them for good.
  Such a drawing is now written as file version 8 and names the release
  that keeps it, so 0.12.1 refuses it by name. Hatching it can keep is
  written exactly as before.

- **A section on a sheet keeps its corners.** A detail traced each face a
  cut leaves at points spaced evenly round its loops, so every corner was
  cut off, and the cut line and the hatching drew the chamfer, on the
  sheet and in the PDF. Each loop is now followed edge by edge: a
  straight side is its two ends, and a curve is followed closely.
  Contributed by Jonas Pedrotti (#114).
- **The Windows installer leaves out OpenGL libraries nothing loads (#77).**
  PyOpenGL carries its GLUT and GLE libraries built for three Visual C++
  runtimes and loads only the newest, so the installer carried two sets that
  were never used, 1.2 MB in all, and every build warned that their runtimes
  were missing. Contributed by MaxKarpyza.

- **A sheet reads in inches in an inch or feet document.** A dimension on
  bare paper wrote its paper millimetres with the document's unit after
  them, so 50.8 mm of paper read 50.8" in an inch document and 50.8 cm in
  a centimetre one. Typing on paper took a bare number as millimetres but
  a unit as the document's, so `1in,1in` on an inch sheet landed 1 mm in.
  A sheet now reads and is typed in the units Rhino's templates give their
  layouts: inches in an inch or feet document, millimetres in a metric
  one. That goes for dimensions on bare paper, on screen and in the PDF
  and DXF, the length beside the cursor, the gumball, Properties, sheet
  sizes and whatever is typed there, where `50mm` and `1in` still mean
  what they say. A dimension over a detail reads the model, as before, and
  print widths and hatch spacing stay in millimetres. A sheet is still kept
  in millimetres, so a drawing opens and plots as it did, and its
  dimensions on bare paper read in the sheet's units too.
- **Text on a sheet is sized in the sheet's units.** In an inch or feet
  document a note's cap height, in Properties and at the `text` prompt, and
  a style's text and arrow sizes at `dimstyle` read and were typed in
  millimetres, so 1/8" text had to be typed as 3.175. They now read and are
  typed in inches there, as CAD letters a drawing in its own units, and
  `5mm` or `1/8"` still mean what they say. An inch drawing's built-in
  styles letter at round inches: Standard 1/8", Small 0.09" and Heading
  1/4", in place of 3.2, 2.2 and 6 mm. A drawing lettered before keeps the
  sizes it was lettered at, and so does one whose units change.
- **Text on a sheet prints as tall as its height.** Drafting measures a
  text height as the height of the capitals, and a note made in the
  on-screen editor was drawn that way. Dimension and leader text and a note
  placed at the `text` prompt gave their height to the font as its size,
  which also holds room for the tails of g and p and for accents, so their
  capitals printed about 0.71 of it: 1/8" Standard text came out 0.09",
  and two notes the same height disagreed. They all print capitals at
  their height now, and a dimension's text sits centred on its line. A
  drawing saved before goes on printing as it did, as text 40% larger
  could crowd what is around it, and the title block, scale bar and
  revision table keep their sizes in any drawing. A note picks anywhere on
  its letters, the end of a long line and a second line included.
- **A solid measures its true volume, whatever its faces are made of
  (#104).** A bow limb from Rhino, a valid solid of 18 NURBS faces, read
  0.8% light, while its area and a fine mesh of it were right. The exact
  volume came from OpenCascade's default integration, which lays one rule
  of up to 61 points across a whole face and, for a volume, counts them
  from the face's edges and one direction of its surface but never the
  other. A small face at the limb's tip, 16 spans across, got as few as 8
  points and read 12% short, and that was nearly all of the 0.8%. A face
  of many spans now has its volume, area and centre integrated span by
  span; a face that is one smooth piece is measured as before. The same
  blind spot read an extrusion of a curve through 30 points 2% heavy, and
  openNURBS sample files up to 1.6% out in volume and 0.8% in area. None
  of those is now off by more than 0.01%, though an area takes about
  twice as long to work out. A NURBS face closed both ways, as a ring
  scaled to an oval is, no longer reads half its volume. Reported by
  DarkBiscuits.
- **A detail's scale is real size in any units (#102).** A detail took
  the model units one millimetre of paper shows for its ratio, which it
  is only in millimetres. In an inch document "1:4" showed four inches to
  the millimetre, 1:101.6, so an 18" part plotted 4.5 mm wide instead of
  114.3 mm. A scale is now a ratio of real lengths wherever it is typed,
  picked or printed. Inch and feet documents are also offered
  architectural and engineering scales by name, from 1" = 1'-0" to
  1/16" = 1'-0" and 1" = 10' to 1" = 100', and `detailscale` and
  Properties take them typed. A sheet drawn before plots as it did;
  outside millimetres its label now says the scale it always plotted at,
  so an inch detail saved as "1:4" reads 1:101.6 until it is set again.
  Changing the document's units keeps every detail, dimension and scale
  bar at its scale, and one undo puts the units, the model and the sheets
  back together; a change of units without a rescale could not be undone
  at all. Reported by DarkBiscuits.
- **A clipping plane cuts a detail as well (#94).** A detail is a view of
  the model, and a section is what most wants putting on a sheet, but
  every detail drew the model whole, whatever the clipping planes said.
  Now a detail takes the same cut as a model view, in every display mode,
  on the sheet and in the PDF and DXF. A hidden-line detail hatches the
  faces the plane leaves the way it hatches its own section, and can
  have both at once. A shaded one closes what it cuts with the model
  view's caps, hatched at the hatch's spacing on the paper and outlined
  at its print width, so the two kinds of detail read alike on one sheet.
  The plane itself is not drawn on a sheet, so a section there is clean.
  Reported by lourencovp.

- **Inside a detail, Properties and Delete follow what you pick (#93).**
  The click before a double-click picks the detail on the sheet, as the
  `detail` command does with one it has just placed, and going inside
  left that pick behind. So a box picked through the detail could be
  moved and changed, but Properties stayed on the detail, and Delete
  took the whole detail off the sheet and left the box. Going into a
  detail now lets go of what was picked on the sheet. Inside one,
  Properties shows what you have picked in the model and Delete deletes
  it, as Copy and the commands already did; with nothing picked, it
  shows the detail you are in, so its scale and view can still be
  changed from there. Reported by lourencovp.

- **A scan at survey coordinates is a scan again, not a set of lines.**
  A point cloud was held in absolute float32, whose grid steps 3cm at half
  a million units and a quarter of a metre at a UTM northing, so a
  georeferenced station had its samples snapped onto the grid's planes:
  2000 points spread over half a metre came back as 98 distinct values
  along one axis, which is what you saw on screen: lines, not a surface.
  A cloud now keeps its points as float32 offsets from a float64 origin
  near it, picked when the cloud is built and carried with it through
  moves, turns, subsets and copies. Offsets are good to a micron wherever
  the scan stands. An E57 station takes the origin from its own pose, so
  the precision is kept from the moment the file is read. The .serp
  container writes the origin beside the (still float32) blob, the
  session record carries it through undo and paste, and a PLY export of a
  far scan is written as doubles rather than rounded on the way out. Old
  files have no origin and open exactly as they did; a file of clouds
  near the world's origin is byte for byte what it was before. Contributed
  by Jonas Pedrotti (#86).

- **A far model goes out of the program with the detail it has.** The
  sweep that followed the two fixes above found the same rounding on
  every other way out of a drawing. A mesh object in a `.serp` was stored
  as absolute float32 and came back from its own file on a 6cm grid; so
  did any shape that went through undo, Copy or Paste. Both now carry an
  origin beside the points, as a scan does. OBJ wrote eight significant
  digits, 3MF six and ASCII STL seven, which put a survey model on a
  decimetre grid in the file; they write enough digits for a micron now.
  A far mesh in a `.glb` or a `.usda` is written about its own origin and
  placed by its node's translation, the way both formats mean a scene to
  be assembled, since glTF positions and USD's `point3f` are float32
  whatever is handed to them. A PLY of a far scan is
  written as doubles. Exporting to the two formats whose own coordinates
  are single precision whatever we hand them (Rhino `.3dm`, whose mesh
  vertices are float32, and STL) now says so, naming the grid the model
  will land on and suggesting STEP instead, rather than quietly
  flattening the detail; it is said about what is written as a mesh,
  since a curve leaves a `.3dm` as a NURBS curve at full precision. On screen, the rubber band, a command's preview
  and a detail view on a sheet were each casting model points to float32
  before the anchor could subtract anything; they no longer do.
  Contributed by Jonas Pedrotti (#86).

- **A millimetre detail at survey coordinates is the size you modelled
  it.** 0.8.1 stopped far geometry swimming while the camera moved, but
  the data arriving at the renderer had already been rounded: the kernel
  cast every display vertex, edge and isocurve to float32 on its way out,
  and that grid is 8mm wide at 100,000 units and 6cm at a million. The
  anchoring subtracts in double precision and so can only give back
  digits the data still has, which left a surveyed building's 4mm reveal
  holding still and wrong, two faces on one grid node fighting over
  every pixel, and a 4mm box out there with no width at all. Display
  coordinates now stay in double precision as far as the upload, where
  the anchor has already made them small, so a georeferenced model draws
  its detail rather than the grid it landed on. The gumball's handles and
  a dashed linetype's segments took the same route and were rounded the
  same way; both now ride the anchor properly. Picking, snapping and a
  clipping plane's cut lines read the same arrays, so they are exact out
  there too. A display mesh keeps its coordinates as float32 offsets
  from the point it sits at, the way a scan does, so four bytes hold a
  fifth of a micron wherever the geometry is and a survey mesh costs no
  more memory than one at home: a million vertices are 96MB of display
  arrays whether they are drawn at the origin or 500 kilometres from it,
  and accurate to 0.2 microns either way. The viewport uploads those
  offsets untouched and folds the mesh's origin into its matrix, a pick
  moves the ray into the mesh rather than the mesh into the world, and a
  clipping plane travels to the mesh instead of the mesh travelling to
  it. Contributed by Jonas Pedrotti (#86).

- **A file holding far geometry says which release can read it.** The
  offsets and their origin are new, and a reader that knows nothing of
  them takes the offsets for the coordinates themselves: a mesh at
  (500,000, 6,200,000) opened in 0.12.1 came back at the origin, with no
  word that anything was wrong, and a save from there made it stick. A
  drawing carrying an origin is written as file version 7 and names the
  release that reads it, the way hatches and user text did; a drawing
  near home is written exactly as before and opens in every release it
  did before. Contributed by Jonas Pedrotti (#86).

- **Zooming in on a far model no longer empties the view.** The clip
  planes wrap the drawing and the grid together, and the near plane is
  held to a millionth of the far one so the depth buffer keeps its
  precision. The grid stays at the world's origin, so for a model at
  survey coordinates the far plane reached 6,200 km back to it and the
  near plane sat 6.5 m from the eye: zoomed in on a survey peg or a patch
  of scan, everything was clipped away until the grid was hidden. The
  grid writes no depth, so it now stretches only the far plane, and the
  near plane is measured against the drawing.

- **A command that finishes before its inputs run out says so (#103).**
  The API's `command` (and so MCP's `serp_command`) and a script's
  `doc.run` raised an error for too few inputs but dropped spare ones
  without a word. With a layout active, `exportpdf` does not ask which
  layout, so `["Seat blank", "C:/work/seat.pdf"]` had the sheet name
  answer the PDF path: the real path was ignored and the reply said it had
  exported, to `Seat blank.pdf` in the working folder. Spare inputs are now
  an error that names them, says which prompt each used input answered,
  and says what the command did, since its result stands. The MCP tool's
  own example passed `extrude` a cap answer it never asks for, and no
  longer does.

- **A model keeps its real size across STEP, Rhino, DXF and .serp (#101).**
  The drawing's units were ignored by most exchange. STEP was written with
  the drawing's numbers and a millimetre label, so a 1 in cube from an inch
  drawing arrived elsewhere as a 1 mm one, and STEP came in as millimetres
  whatever the drawing was in. A Rhino file came in at its numbers rather
  than its unit system, and a .3dm we wrote always said millimetres.
  Merging a .serp saved in other units kept its numbers. STEP is now
  written in the drawing's unit, and STEP, .3dm and merged .serp files are
  scaled into it, objects on hidden layers too, with a merged file's named
  views and history lengths along with them. Import and Open say when they
  converted ("converted from inches to millimetres"), and the API's
  `import_file` returns that as `notes`. Every DXF we wrote, model or
  sheet, also said it was in metres, which is ezdxf's default; it now says
  what it is in. DXF import still takes a file's numbers as they are.

- **A Front or Right view of a far model sorts its faces again.** A
  parallel view spreads the depth buffer evenly through its depth range,
  and that range reached back to the grid as well as the model, so the
  grid and whatever is drawn on the construction plane stayed inside it.
  With the model 6,200 km out and the construction plane still at the
  world's origin, faces were sorted in steps of 0.4 units: a window 4 mm
  proud of its wall went behind it. The range now wraps the model alone,
  and the grid, a rubber band on a far construction plane or a ghost
  outside the model are drawn with their depth clamped rather than
  clipped away.

## 0.12.1 (2026-10-22)

### Added

- **Objects in the same place offer themselves on a click.** A duplicate
  sitting exactly on top of another could only be told apart by holding
  the button still or Alt-clicking, and nothing on screen said a second
  one was there at all: one of them was unreachable until you knew the
  trick. Now a plain click where two objects are in the same place opens
  the chooser by itself. Only there. Something merely behind something
  else is picked in front the way it always was, or a click in a full
  drawing would be a menu every time, and a curve lying on a face still
  goes to the curve, which the pick has always decided deliberately.
  Objects that are in the same place but come to the same selection, a
  group answering for its members, are not a choice and are not offered
  as one. Holding the button still and Alt-click are untouched: they
  reach what is behind, which is a different question. Contributed by
  Jonas Pedrotti (#90).

- **Hatch asks for its pattern, spacing and angle in one popup (#45).**
  What used to be three prompts one after another is a single window with
  the three together, so what the hatch is made of can be read off and
  changed in one place, as Rhino's hatch dialog does. A solid pattern
  greys out the spacing and the angle, which it has no use for. Nothing
  that answered the prompts stops working: without a window, in a macro,
  a script, an MCP call or a journal replay, the same three questions are
  asked in the same order as before, and an answer typed after the
  command's name (`hatch Solid`) is taken as typed, with the popup left
  closed. The area about to be filled is ghosted while the question
  stands, the way the regions are while they are being picked, so a
  hatch is never chosen for an area you cannot see.

- **Boundary mode for Hatch (#45).** Two outlines running through each
  other leave regions nobody can guess at, so Hatch asks which of them to
  fill: click a region to keep it, click it again to let it go, All
  (Alt+A) for every one, Enter to finish, with what you are about to get
  ghosted as you move. You can now take the overlap of two curves on its
  own, or fill what would otherwise be a hole. It is asked only where the
  answer is not already obvious: one closed curve is its own boundary,
  curves lying apart make one hatch each, and a curve inside another is
  its hole, so all three are filled straight away as before. It is the
  same question CurveBoolean asks, asked from the same place, so what you
  learn in one works in the other.

- **A hatch takes Trim, Split and DupBorder (#45).** DupBorder hands back
  the closed curves around a hatch, the hole as its own curve. Trim and
  Split cut it with curves the way they cut a surface, and the pieces are
  hatches rather than loose linework: each keeps the pattern, angle and
  spacing it was cut from, and draws its lines where the whole one did,
  so the halves still line up across the cut.

- **CurveBoolean can keep the curves it worked from.** KeepObjects leaves
  them where they are instead of consuming them, for when the same
  outlines are about to be booleaned another way, or are the construction
  the rest of the drawing is set out from. The default is what it always
  did.

- **Rhino's Attribute User Text is kept.** The keys and values an object
  carries in a .3dm were dropped on import, so a round trip through
  Serpentine3D lost a drawing's part numbers, rooms and schedule data for
  good. They now come in with each object, hidden ones included, and from
  the parallel importer as from the plain one; a .serp keeps them; and
  .3dm export writes them back in the order they came. A placed block
  arrives as its pieces, so each piece keeps its own keys and takes any it
  lacks from the block that placed it. Properties lists them under User
  text, a table where you add, rename, change and remove pairs as in
  Rhino's panel, each edit one undo step. Clearing a value takes its key
  away and keys match whatever their case, both as in Rhino, and Delete in
  the table takes the picked pair away, not the object. `setusertext` and
  `getusertext` do the same from the command line, and `scene_info` reports
  them to scripts and assistants. A .serp holding user text asks for this
  release or newer, since an older one would open it and drop the keys
  without a word; a file with none opens in every release it did before.
  Asked for on the forum.

### Changed

- A picked row in a table (User text, and the settings dialog's aliases
  and shortcuts) shows in the theme's gold rather than the system's blue.

- **Fillet asks only what it cannot read off the clicks.** The prompt
  opens on "Select first curve" with Radius and Trim beside it, and both
  stay there through the second pick: type a number and that is the
  radius, type `t` and Trim flips, and the question still stands. Each
  curve is picked near the corner it is to make, which is also what says
  which side of a crossing to keep, so the separate corner click and the
  radius drag are gone and the fillet is made as soon as the second curve
  is picked. Radius 0 is Rhino's sharp corner: the curves are cut back,
  or carried out, to the point they cross at, so curves that stop short
  of each other now fillet instead of failing. Trim=No leaves both curves
  where they are and adds the arc on its own. The radius and Trim are
  remembered for as long as the program runs, as Rhino remembers them,
  and open at 0 and Yes again when it is started afresh. Contributed by
  Jonas Pedrotti (#95).

- **Fillet's scripted input is now radius, curve, curve.** The radius is
  an option on the prompt, so a script, macro or recorded journal gives
  `[radius, curve, curve]` instead of `[curve, curve, corner, radius]`.
  Those using the old order stop working and need the new one. The radius
  takes units as the old prompt did: `2mm`, `0.5in` and `1/2"`.

### Fixed

- **Both pieces of a hidden object keep its look.** A hidden .3dm object
  that converts to two pieces, a sewn solid and the faces that would not
  sew, gave the second piece none of the object's colour or material once
  it was shown, though a file opened with it showing gave both. Now it
  gets them, and the object's user text.

- **A glTF, USD or FBX export is the size of the model.** glTF measures in
  metres, and the export wrote document units into it, so a 20 mm ring
  opened in Blender 20 m across, as it would in anything else that shows
  glTF at real size. FBX did the same by saying every model was in metres.
  USD said every model was in millimetres, so one drawn in inches came in
  25.4 times too small. All three now come out at their real size,
  whatever units the document is in.

- **Delete works from an empty command line.** Typing a command leaves the
  keyboard in the command line, and Delete went nowhere from there, so
  Ctrl+A then Delete picked everything and deleted nothing. An empty
  command line now hands Delete to the model, on a sheet as well, and with
  text typed Delete still edits the text. Contributed by DarkWrangler (#97).

- **Fillet carries a drawn curve on to its corner (#95).** Two curves that
  cross nowhere were refused, however near they lay and wherever they
  were picked. A line or an arc is carried out to a corner by its own
  geometry, which is how a gap between two of those has always been
  bridged, but a drawn curve stops where it stops and has no more of
  itself to read. It now runs on straight, the way it was heading when
  it ended, until it meets the other curve, and that straight bit is
  part of what comes back: nothing anyone drew is moved or redrawn. Two
  curves that head away from each other still have no corner, and still
  say so.

- **Fillet no longer fails on a polyline, or eats the rest of it (#95).**
  Picking a curve made of more than one piece raised
  `Standard_TypeMismatch: TopoDS::Edge`; the piece nearest the pick is
  the one filleted, and everything else the polyline is made of comes
  through the fillet untouched instead of being dropped. What lay past
  the corner on the side nobody picked is what the trim takes, as it is
  for a single curve. Where the kernel rounds a crossing on the side
  nobody picked, only its arc is taken and both curves are cut to the
  corner, so what is kept is what was clicked.

## 0.12.0 (2026-10-17)

### Added

- **CurveBoolean (`curveboolean`, `curvebool`) (#67).** Overlapping
  closed curves on one plane split it into regions the way a Venn
  diagram does, and you click the regions to keep: click one to keep
  it, click it again to let it go, or press Alt+A (or type All) to keep
  every region. The regions you are about to get are previewed as you
  move. Enter finishes, and a closed curve comes back round each kept
  outline, with the seams between neighbouring regions fused away and
  holes kept as holes. The picked curves are replaced. Open curves and
  curves off the first one's plane are skipped with a word about each,
  a single closed curve is left as it is, and two regions that only
  touch at a corner come back as two curves.

- **A section cut's line has its own width and colour (#82).** The line
  round a cut face used to be the same 0.5 mm of ink on every sheet, and a
  clipping plane in the model drew no line round its caps at all. Now the
  layer page in Properties has a Cut line width (in millimetres on the
  paper, or None) and a Cut line colour (Ink, the layer's colour, or one
  of its own) beside the section hatch. An object with a section style of
  its own carries its own cut line too, all of a piece the way Rhino's
  section style does, and starts from its layer's. The sheet, the PDF and
  SVG plot, and the caps a clipping plane leaves in the model all draw it.
  Scripts set it with `cut_line_width` and `cut_line_color` in a layer's
  style. Files from before open with the 0.5 mm of ink they always had.

- **Interface scale and font (Settings → Display).** A scale slider,
  100% to 150%, grows the whole interface (text, icons, panels), and an
  interface-font picker (with the system default as a choice) applies
  immediately. Both stick between sessions. The scale needs a restart,
  so the page shows a live preview of the Properties panel at the
  chosen size, marks the new scale "after restart", and the footer says
  so beside **Restart now**. Closing the page with a new scale waiting
  asks once: restart now, or keep it for the next launch. The restart
  brings the open document back as it was, unsaved changes included,
  and if the new session never gets going, the next launch offers that
  work back. GitHub #74.

- **Variable-radius fillets swept over the whole smooth chain
  (`filletedge`).** A radius used to be one number, or at best a
  `start,end` pair applied edge by edge. Now `filletedge` takes
  `u:r;u:r;…` — positions from 0 to 1 along the tangent chain the picked
  edge belongs to, each with its own radius — and the kernel interpolates
  the law across the entire chain, the way SolidWorks sweeps a
  variable-radius fillet over one. `start,end` now varies along the whole
  chain too, not each piece of it separately, and fewer than two points, a
  position outside 0–1, or a non-positive radius is refused with a word
  about which one. A chamfer keeps to a single distance and says so,
  instead of dying in the bindings.

- **Different sizes on different edges (`fillet_edges`).** The core
  call takes `radii=[...]` — one constant size per picked edge, matched
  in order, the way SolidWorks' constant fillets let neighbouring edges
  take different sizes, and the way FreeCAD's Part fillet edits them.
  A chamfer may take a distance per edge too. Where picked edges merge
  into one tangent chain, the last of their radii rules it.

- **The blamed edges stay selected.** When the kernel refuses a fillet,
  the error now carries the edges it choked on, and `filletedge` keeps
  exactly those selected after it reports — the culprits are already
  highlighted, and the next radius is one number away.

- **Straight or smooth between the radius points.** A variable fillet's
  points were always joined by the kernel's own smooth interpolation;
  `filletedge` now asks, and `fillet_edges` takes `transition=`, so
  the radii can also run straight from point to point — SolidWorks' two
  transition types for a variable fillet.

- **Every corner of a polyline rounded at once (`filletcorners`).** A
  rectangle took four passes of `fillet` and joins in between; the new
  command takes one radius and rounds all the corners of a polyline in
  one pass, straight and arc pieces alike. Closed ones come back closed
  and open ones keep their ends, joints that are already smooth are left
  alone, and a radius that would make two rounds overlap is refused
  with the piece's number.

- **A variable law may taper to zero at its ends.** A law point could
  never take a zero radius; now the law's end points may — the blend
  thins out to a knife edge the way SolidWorks' variable fillet tapers
  at a chain's end. Interior points still need a positive radius, and
  at least one end has to stay positive, with a word about which rule
  was hit.

- **`filletcorners` rounds arc corners too.** A polyline corner where a
  straight piece meets an arc — or two arcs meet — used to be skipped
  and only line-to-line corners rounded; now every corner of the
  polyline rounds in the same pass, the piece between two rounds is
  trimmed along its own arc when it has to be, and a radius that would
  eat it backwards is refused with the piece's number, as before.

### Changed

- **A fillet never hands back a broken solid.** The kernel sometimes
  reports success and still returns a shape that fails its own solid
  checks — a radius wider than the plate it runs along left a body the
  mesher and the printer both choke on. The blend now checks its result
  before returning it, and a broken one is reported like any other
  failure, with the advice to go smaller.

- **A dirty input gets one repair pass.** An imported shape that fails
  its solid checks used to make the blend die with whatever the kernel
  said about it; now the shape is repaired (ShapeFix) and the blend is
  retried on the repaired solid — picked edges re-resolved onto it, and
  the retry skipped when the repair rebuilt the wire layout — before the
  failure stands.

- **The failure line names the way the blend died.** A chain whose
  surface comes out twisted and one the blend could not walk along used
  to share the generic "failed the blend" line; each now says which, so
  a shallow-angle twist and a too-large radius read differently.

- **`fillet` works in the plane the curves already live on.** Two curves
  were filleted in world XY at the corner's height, so an L drawn on a
  tilted construction plane came back as "radius too large or curves not
  coplanar in XY". The plane now comes from the curves themselves — two
  straight pieces span their own plane, and an arc donates its circle's
  axis when the other edge lies in it — with the construction plane kept
  as a hint for the pairs that leave it open.

- **A fillet that does not fit names the largest one that does.** When the
  kernel refuses a radius, `filletedge` bisects down from it and echoes
  "the largest radius that fits is about 4.93" for that object, instead of
  leaving "try a smaller value" as the whole conversation.

### Fixed

- **A file opened by double-clicking it no longer asks to be saved.** A
  document handed over on the command line (a double-click, `serp3d
  file.serp`, or Open With) came up marked as changed, so closing it
  untouched asked whether to save. It now starts saved, as it does from
  File → Open.

## 0.11.0 (2026-10-11)

### Added

- **Layers in Properties.** Pick a layer in the Layers list and Properties
  shows it: name, colour, linetype, screen width in pixels, print width in
  millimetres, section hatch, visible and locked, each on its own labelled
  row instead of a narrow column. With several layers picked, a value they
  share is shown and one they differ on is blank; setting it sets it on all
  of them, as one undo step. "Move selected here" puts the selection onto
  the layer, and "Select objects" selects what is on it.

- **Every Properties page says what it is showing.** Each page opens the
  same way: a mark and the kind of thing in gold ("Object", "Objects",
  "Layer", "Detail", "Text note"), then its name, then one line of what and
  where, such as "Solid on Default", "2 solids, 1 curve on 2 layers",
  "3 objects on this layer" or "1:50 · frame 160 × 120 mm". The tab and
  the header come from one description, so they always agree. That line
  replaces the Type row.

- **A layer sets its hatch's angle, spacing and colour (#40).** A layer
  used to name its section hatch's pattern and nothing else, so every cut
  in a drawing was hatched at 45 degrees, 2.5 mm apart, in the one grey.
  The layer page now has Hatch angle, Hatch spacing (millimetres on the
  printed sheet, so a 1:50 and a 1:5 detail hatch alike) and Hatch colour:
  Ink, the near black the rest of the sheet is drawn in, the layer's own
  colour, or one chosen for it. Angle and spacing show only for Lines and
  Cross, and the colour row hides for None. Screen and plot draw the same
  thing, and a flood in a colour keeps its outline. The layer command asks
  for angle and spacing after a line pattern; a hatch drawn by hand on a
  sheet starts from the layer's, and one dropped on a cut takes the cut's
  angle, spacing and colour. Scripts and the assistant can set all of a
  layer's look with `layers(action="style", style={...})`, and the scene
  info now reports each layer's linetype, widths and hatch.

- **An object can have its own section hatch and print width (#40).**
  Colour already worked this way: an object takes its layer's unless it
  is given one. Now hatching and print width do too, so one column among
  the walls can be cut solid, or plot heavier, without a layer made for
  it. On a solid's Properties page, Section hatch says "By layer (Cross)"
  until a pattern is chosen; the object's own hatch then starts from its
  layer's angle, spacing and colour, which get rows of their own. Print
  width takes By layer, Default or a width in millimetres, and an object
  with its own print width draws its edges at the matching screen width
  unless the layer's screen width was set by hand. Copies keep what the
  original overrode. The new `printwidth` and `sectionhatch` commands set
  them on a selection, and `matchprops` now copies both.

- **A clipping plane closes the solids it cuts (#40).** A clipping plane
  used to leave a solid hollow, showing the backs of its own faces where
  it was cut. Now the cut face is capped and drawn the way the solid's
  section is: a darker shade of the solid with its hatch's lines over it
  in their colour, flooded for Solid, plain for None. The cap is worked
  out on the graphics card every frame, so it follows a plane as it is
  dragged, two planes trim each other's caps, and solids of one material
  that overlap still cap as one. The hatch lines keep still on the cut
  while the view turns, falling about as far apart as the layer's spacing
  asks on screen. Caps show in the shaded, rendered and analysis modes,
  not in wireframe or ghosted.

- **A Sheets list, beside Layers (#38).** The layouts were a strip of tabs
  along the bottom, which is lost once a set runs to dozens. The panel
  under Properties now has two tabs, Layers and Sheets. Sheets lists the
  set the way it is bound: a number on each sheet (A-101), sheets in
  groups that can sit inside each other, dragged to reorder or regroup,
  in the order they print in, which is also the order of the tabs along
  the bottom (now labelled with their numbers). A click picks a sheet and
  Properties shows it, with its number, name, paper, orientation and
  group, and links to open it and print it; a double-click opens it, and
  the sheet on screen has the gold dot the current layer has in Layers.
  Picking a sheet lets go of a picked layer, and the other way round.

- **A detail can leave layers out (#38).** Each detail now has its own
  list of layers it hides, as Rhino, Revit and Archicad set visibility
  per view: a plan and an enlarged detail on one sheet can show different
  layers, and the model and every other detail keep showing them. Pick a
  detail and its Properties page lists the layers hidden in it, with Show
  beside each and a list to hide another; a sublayer goes with its
  parent. The screen, the PDF, the plot and the DXF all leave them out.

- **Print sheets from a dialog (#38).** `print` (also on a sheet's page
  and in the Sheets list's menu) opens a dialog listing the set with a
  box for every sheet and group, starting with the sheets picked or the
  one open, and prints them to a PDF file or to a printer, each sheet on
  its own paper size and orientation. Scripts typing `print` with no
  window still get `exportpdf`'s prompts; `exportpdf` keeps `pdf` as its
  short name.

- **Panel icons.** Properties and Layers now carry an icon at the left of
  their title bars, sliders and a stack of sheets, so the two stacked
  panels tell apart at a glance.

### Changed

- **The Layers list is names and switches.** Each row is the layer's name,
  an eye to show or hide it, a padlock to lock it, and its colour. The
  Type and Print columns are gone from the list: linetype, screen width,
  print width and section hatch are edited on the layer's page in
  Properties, where each says what it is and in what unit. The switches
  draw as an eye and a padlock instead of an unlabelled check box under a
  blank header, a click anywhere in the cell flips them, and each tooltip
  says what a click will do. Locking a layer had no button before; now it
  is one click, and a locked layer's objects are greyed and cannot be
  picked. A layer under a locked parent shows a dimmer padlock and names
  the parent in its tooltip. Like the eye, the padlock on a picked row
  switches every picked layer and keeps them picked.

- **Properties and Layers share one spacing.** Set beside the layers
  mockup they were drawn from, the panels now match it: layer rows are
  28 px tall with a faint line between them and no frame round the list;
  the layer new objects go on has a gold dot and the rest an empty ring,
  so the names line up; the object count sits muted at the right end of
  its row instead of in brackets after the name. In Properties the kind
  line ("LAYER", "OBJECT") is a tracked monospace label, the name is a
  step larger, a seam closes the header off from the fields, every page
  stands 10 px in, and Select objects and Move selected here are gold
  links rather than buttons.

- **A layer's screen width follows its print width (#40).** The two
  widths used to know nothing of each other, so a wall given a 0.7 mm pen
  still drew on screen as thin as everything else. Now the screen width
  is worked out from the print width, at 4 px a millimetre and never under
  a pixel, so a 0.35 mm pen draws at the 1.4 px layers have always had,
  0.5 mm at 2 px and 0.7 mm at 2.8 px. The layer page shows it as
  "From print (2.8)". Type a width of your own and it stays put whatever
  the print width does; choose From print to let go again. Layers in
  older files whose screen width somebody changed keep it; the rest
  follow their print width.

- **The selection stays while you look at a layer.** Picking a layer no
  longer competes with what the viewport has selected. Once both are live,
  the Properties title becomes two tabs, the selection with a gold pointer
  and the layer with the Layers icon in its own colour, and a click switches
  between them. While
  the layer is shown, the selection is drawn in a dimmed gold, so full gold
  still means "this is what Properties is editing". Escape lets go of the
  layer first and the selection after; selecting something else lets go of
  the layer too.

- **macOS 14 or newer.** The Mac disk image is built on Qt 6.12, which
  needs macOS 14 Sonoma; 0.10.9 ran on macOS 13. Opened on an older Mac,
  the app now says which version it needs instead of failing to start.

- **The Linux build ships what the tests ran on.** The AppImage used to
  take the newest version of every library on the day it was built, so it
  shipped Qt 6.12 while the tests still ran on 6.11. It now installs the
  exact versions the lock file pins, and the lock is on Qt 6.12.

### Fixed

- **A clipping plane cuts the way you are looking.** Drawn in Top, a
  clipping plane now cuts away what is above it and keeps what is below,
  as Rhino 8 does: the side toward the view it is drawn in goes. It used
  to face whichever way its rectangle was dragged, so one diagonal cut
  down and the other cut up. Flip still turns it round.

- **Seen head on, a clipping plane says which way it cuts.** From Top, a
  clipping plane's arrow runs straight into the screen or out of it and
  showed as a dot, so a plane cutting down looked the same as one cutting
  up. A ring now stands at its middle: a cross in it when the arrow runs
  into the screen, so the plane takes away what lies between you and it,
  and a dot when it comes out, the drafting signs for an arrow square to
  the drawing. The arrows and the ring are drawn at a true width; drivers
  that cap lines at one pixel drew the arrow as a hairline.

- **A clipping plane can be clicked from the side.** In a shaded view a
  click asked only for an object's faces, and a plane seen edge on has
  none on screen, so only a selection band over a corner caught it. A
  click that misses a face seen edge on now tries its edges, as a
  wireframe click does. The same went for any flat surface seen edge on.

- **Shift draws a square frame.** Holding Shift on the second corner of a
  rectangle, a box's base or a clipping plane flattened the frame onto a
  line through the first corner: Shift is the momentary ortho override, and
  ortho keeps a pick on an axis. A clipping plane drawn that way made
  nothing, and only letting go of Shift made anything. On a frame, Shift
  (or ortho left on) now draws a square, its side the longer of the two
  the cursor spans, on the side the cursor is on, in the model and on a
  sheet. Lines and every other pick still keep to an axis.

- **Scaling a clipping plane keeps it cutting.** Scaled along one axis,
  with the gumball's handles or Scale1D, Scale2D or ScaleNU, a clipping
  plane became a NURBS surface: still flat, but no longer read as a
  plane, so it stopped cutting and its arrow vanished. A flat face now
  stays a true plane under any scale or shear, and keeps the side it
  cuts. A plane saved after an earlier build scaled it cuts again, but
  that build lost which way round it was: if it was flipped before it was
  scaled, it now cuts the other way, and Flip turns it back.

- **Panels start below their title bars.** Properties and Layers ran 5 px
  under their title bars, so the picked layer's highlight overlapped the
  Layers bar and the gold kind line sat hard against the Properties bar.
  The header at the top of every Properties page now has room above it
  and lines up with the rows below it.

- **A section hatch of None leaves the cut empty (#40).** A layer nobody
  had set showed "None" for its section hatch, yet every cut through it
  was hatched with lines, so choosing None changed nothing on the sheet.
  An unset layer now says Lines, the fill its cuts have always had, so no
  existing drawing changes. None is a choice of its own: the cut keeps its
  outline and nothing else, on screen and on the plot. Hatching such a cut
  by hand opens on the layer's pattern rather than on None.

- **One edge between the viewports and the panels.** On builds with Qt 6.12,
  a window layout saved by a version from before 0.10.0 pulled the viewports
  out of their own area on launch. That left an empty strip between them
  and the panels, with two edges to drag. Widening the panels and narrowing
  them again, or maximising the window, opened a gap there that the
  viewports never filled. The viewports now stay in their own area, so the
  panel edge is the viewports' edge again and they follow it both ways.

- **The app says when OpenGL fails.** When the graphics driver gave no
  OpenGL context, after a driver update that needs a restart for example,
  Serpentine3D opened a window that never painted: other windows showed
  through it and the splash stayed up saying Ready, with the reason only
  in the system log. Now a message says the drawing area cannot be shown
  and what usually fixes it, the splash closes, and the reason is written
  to stderr as well.

## 0.10.9 (2026-10-07)

### Added

- **Vertical Move and Copy (#49).** Press `V` then Enter, or choose
  `Vertical=Yes`, to constrain the displacement to the construction plane's
  normal. Pick a destination or type a signed distance, including units;
  previews follow the constraint and Copy keeps it for repeated copies.
  Keyboard shortcuts and aliases accept `! _Move _Vertical` and
  `! _Copy _Vertical` to start with Vertical enabled.

- **SetPt on subobjects, with live previews (#62).** Held faces, edges and
  curve segments now accept SetPt. The preview shows the rebuilt parent,
  including adjoining faces and shared corners. Supported circular caps and
  untrimmed NURBS faces retain their native geometry. Operations that would
  collapse or break the geometry leave the original intact.

### Fixed

- **Grouping and ungrouping preserve selection (#63).** The resulting group
  or ungrouped objects stay selected, ready for the next command.

- **Clipping planes retain their drawn elevation (#64).** The rectangle is
  parallel to the construction plane at the first corner's depth, rather
  than being projected onto the construction plane at Z=0. Preview and
  committed geometry use the same elevation, including on rotated planes.

## 0.10.8 (2026-10-05)

### Added

- **SetPt previews its pending result (#47).** Curves, surfaces and standalone
  points show a temporary preview in every viewport while choosing or typing
  target coordinates. Changing X/Y/Z refreshes the preview, including turning
  all axes off and back on. Confirmation or cancellation clears the preview.

- **Type `0` for the world origin.** At position prompts, `0` means `0,0,0`,
  including after another point or on a moved construction plane. Dimension
  and factor prompts continue to treat it as a numeric zero.

- **Bring back the side toolbar from View > Tools Toolbar.** The checked menu
  item follows the toolbar's visibility and restores it after closing it or
  reopening a saved layout with the toolbar hidden.

### Fixed

- **Fillet imported STEP solids with the normal Fillet tool.** Fillet accepts
  curves, solids and surfaces, and uses preselected solid edges when present.
  Whole-object mode explains that it rounds all edges. Geometry failures give
  smaller-radius or specific-edge guidance, and failed edge selections stay
  available to retry, including when some objects succeeded.

- **Make2D hidden lines default to the Hidden linetype (#51).** Newly created
  `Make2D hidden` layers use short dashes, with output curves inheriting the
  layer style. Later Make2D runs preserve existing output-layer styles.

- **Layer names stay readable while renaming (#52).** The inline name editor
  uses the layer row's full height without the padding of a standalone text
  field, so letters are no longer cut off while typing.

## 0.10.7 (2026-10-02)

### Added

- **Default modelling shortcuts (#50).** Group and ungroup use Ctrl+G and
  Ctrl+Shift+G; hide and show all use Ctrl+H and Ctrl+Shift+H; lock and
  unlock all use Ctrl+L and Ctrl+Shift+L. Ctrl+T starts Trim and Ctrl+J
  joins. F8 toggles Ortho, F9 toggles grid snap, Ctrl+W zooms into a window,
  and Home/End undo and redo camera changes. Ctrl+Shift+E fits the model
  alongside the existing Ctrl+E. Older settings receive these presets
  while keeping custom bindings. Ortho and grid snap can change during an
  unfinished drawing without cancelling it or changing the repeat command.

- **Keyboard defaults are visible and editable.** Settings > Shortcuts
  includes the existing file, clipboard and view bindings alongside the
  modelling presets. Removing a key keeps it unbound after restart;
  Restore keyboard defaults resets just the keyboard. Duplicate keys show
  a conflict while retaining the last valid assignments. Menu shortcuts
  follow edits immediately, with Show all and Unlock all labelled explicitly.

- **Preview the rebuilt object when transforming subobjects (#48).** Move,
  Rotate and Scale show the complete parent geometry while editing held
  faces, solid edges or curve segments, including the neighbours that follow
  the edit. The original stays in place until confirmation, cancellation
  clears the preview, and unsupported edits are refused as before.

### Fixed

- **Make2D curves can be selected and measured safely (#55).** Some projected
  curves carried only a two-dimensional curve, and measuring their length
  in Properties crashed the geometry kernel. Both Make2D output paths now
  build the missing three-dimensional curves. Older saved drawings are
  repaired before measurement too, keeping their projected geometry.

- **The clipping-plane arrow points toward the visible half (#44).** The
  purple indicator faced the hidden side. It now follows Rhino's convention,
  and command feedback explains its direction. Existing saved clipping
  planes keep cutting the same half of the model.

- **GPU buffers stay with their owning OpenGL context.** Reusing buffers
  between contexts that did not share resources caused a native NVIDIA
  driver crash. The cache now follows the context group that owns each
  buffer, and deletion waits for that group to be current. Clipping state
  is cleared after a failed draw. Native fault traces and paint errors are
  saved to `~/.serpentine3d/crash.log` to help investigate further reports.
  The exact Windows incident in #53 remains unconfirmed.

- **Tests default to headless rendering.** Without an explicit Qt platform,
  tests use offscreen rendering with Mesa, keeping their windows off the
  desktop. An explicitly selected Qt platform still wins.

- **Windows validation uses the platform's paths and fonts.** Drop tests
  compare file paths consistently, picture tests complete their graphics
  stubs, and offscreen Qt uses the runner's installed fonts.

## 0.10.6 (2026-10-01)

### Added

- **Choose the gumball's alignment (#41).** Type `GumballAlignment`, or
  click the small tag beside the gumball, to choose CPlane, Object, World
  or View. View follows the viewport's view plane. Object follows the
  direction of a line or the plane of a flat curve or surface, and the
  axes of text, hatches and pictures. Solids and selections of several
  objects keep the CPlane. The choice is saved and shared by every pane.

- **SketchUp files import (#42).** File > Import and drag and drop take a
  `.skp`, on Linux, Windows and Mac, with no SketchUp needed: SketchUp's own
  reader is a Windows and Mac SDK, so on Linux nothing could open one. The
  file is read by [OpenSKP](https://github.com/iamahsanmehmood/openskp), which
  reads the format without it. Each group or component placed at the top of
  the model comes in as an object for every separate body it holds, its
  faces joined into a solid where they close, so push/pull, booleans and
  fillets work on it, facing outward however SketchUp had them wound. Stray
  edges come in as curves beside it, and what one group made is grouped so
  it selects together. Faces loose at the top come in one object per tag.
  Tags become layers with their colours and visibility, taken from the
  faces when a group itself is untagged, and material colours come across.
  Sizes are converted from SketchUp's inches. Curved surfaces arrive as
  SketchUp's facets with every edge showing, and textures, face-by-face
  colours, scenes and dimensions are not imported. Some files saved by
  SketchUp 2018 and 2019, and by very old versions, cannot be read yet, and
  say so with the way round it: export from SketchUp as OBJ, FBX or DXF.

### Fixed

- **Switching the gumball preserves its alignment (#41).** Turning it off
  and on used to forget the alignment, and choosing an alignment after
  that could fail. Both settings now keep each other, and the on/off
  switch applies to every pane.

- **Ctrl+V pastes text into the command line (#37).** An empty command
  line hands Ctrl+V to the window so that it can paste copied objects, and
  paste only knew about objects: a command name or a coordinate copied from
  anywhere else could be pasted with a right-click, or with Ctrl+V once
  something was typed, but not with Ctrl+V into an empty line, which is
  where it is wanted. Paste now does what Rhino's does. Text on the
  clipboard goes to the command line, or to the Assistant when that is
  where you are typing, and objects paste when objects were copied last.
  Copying objects now puts them on the system clipboard as well, so text
  copied before them cannot win against them, and pasting that copy
  somewhere else gives a line saying what was copied.

## 0.10.5 — 2026-09-30

### Added

- **A hatch in the model, and hatches in and out of DXF (#33).** Until now
  a hatch could only be drawn on a layout, and `hatch` anywhere else said
  so. In the model it now fills the closed flat curves you pick, a curve
  inside another being a hole, and places one hatch object for each region
  they make. The curves are kept, as Rhino keeps them. A hatch is its own
  kind of object: it moves, turns, scales and copies as one, its lines turn
  with it and their spacing scales with it, and Properties changes its
  pattern, spacing or angle in place as one undo step. Its area is the area
  it covers, and it snaps to its boundary rather than to every line. Lines,
  cross and solid are the patterns, as on a sheet, and the pattern starts
  from the layer's. A solid hatch is drawn flat, and filled in every display
  mode. DXF `HATCH` entities now import as hatches, their boundaries built
  exactly and their pattern read as its angle and spacing, a pair of
  directions at right angles as a cross; dashes are not drawn, so a dashed
  pattern comes in as its lines. Hatches export to DXF as `HATCH` entities
  and to `.3dm` as their curves, since rhino3dm cannot write a hatch. A
  file holding a hatch needs this release or newer to open. `selhatch`
  selects them.

- **A question's answers can be clicked.** A prompt such as mirror's
  "Keep original? (Yes/No) <Yes>" could only be answered by typing or by
  Enter. Its answers now show as chips on the command line, as Rhino puts
  them on its own, the default outlined; clicking one is the same as
  typing it, and a right-click still takes the default. A question with a
  long list of answers, such as which block to insert, is still typed.

### Fixed

- **A Ctrl+Shift band holds faces even when you let go of the keys first
  (#43).** The band read Ctrl+Shift off the mouse release, so holding the
  chord, sweeping, and letting go of the keys a moment before the button
  turned a sweep for faces into an ordinary band that selected the whole
  solid. The keys a band starts with now decide what it is for; keys
  first pressed partway through a sweep still count, and a Shift band let
  go of early still adds to the selection.

- **A PDF saved from the file chooser is no longer named `.pdf.pdf`
  (#39).** Printing sheets to "sheets.pdf" wrote "sheets.pdf.pdf". The
  chooser adds the chosen format's extension to a name typed without one,
  but kept a typed extension only when it was a format Export writes, and
  PDF belongs to `exportpdf` alone. SVG sheets, viewport captures and
  turntable videos were doubled the same way. A name ending in an extension
  the chosen format lists now keeps it.

- **The Osnap bar shows when object snaps are off.** Switching snaps off
  with the bar's On button, the `osnap` command or a key bound to it
  greyed out On alone, while End, Mid and the other types you had set
  stayed lit, so the bar with snaps off looked just like the bar with them
  on, and nothing snapping looked like snapping being broken. The master
  now reads Off, and the types go quiet with it, a dashed outline instead
  of a lit button, keeping their settings for when snaps come back on.

- **Scale, Scale1D, Scale2D, Mirror and Rotate work on everything picked on a sheet (#36).**
  Pick a polyline, a detail or a dimension on a layout, type `scale`, and
  the command asked for model objects no click on paper can give, so it
  could only be cancelled. `move` and `rotate` had learned to ask the sheet
  first; the scale family had not, and being declared model-only it would
  have refused a paper point anyway. On a sheet they now scale what is
  picked there, in paper millimetres: paper geometry and pictures as
  shapes, a detail's frame (its drawing scale kept, so a 1:50 detail stays
  1:50 and shows more or less of the model), and annotations by their
  points, with text height, dimension offset and hatch spacing following a
  uniform scale. `scale1d` moves text and dimensions without distorting
  them. A locked detail stays put and says so, as it does for `move`.
  `mirror` had the same fault and works on a sheet too, keeping the
  original or not as in the model. Text keeps reading forwards and moves to
  where its mirror image would be, as AutoCAD and Rhino treat text by
  default; a dimension stays on the mirrored side of what it measures; a
  hatch's lines turn with it; and a detail frame moves to its mirrored place
  at its own size, since a view of the model cannot itself be mirrored.
  Drawing the mirror line on a sheet ghosts the result, as it does in the
  model, and in both the ghost now stays up while `mirror` asks whether to
  keep the original: without it, a mirror waiting on that answer looked
  exactly like one that had done nothing.
  `rotate` already turned paper geometry and pictures on a sheet but
  refused a pick with anything else in it; it now turns everything. Notes,
  which are always drawn level, orbit the pivot and stay level, and a
  detail frame moves to its turned place at its own size; dimensions,
  leaders and hatches turn properly. The sheet gumball's rotation ring,
  offered only when paper geometry alone was picked, now shows for any pick
  and turns it all the same way, live as you drag, with Alt to turn copies.
  Shift on its pad, which scaled only notes and paper geometry and quietly
  moved anything else instead, now scales everything picked the way `scale`
  does: a detail's frame grows and keeps its drawing scale, and text height,
  dimension offsets and hatch spacing grow with it.

- **Trim takes the part you click, in one click (#31).** After the cutters,
  trim asked for the object to trim and then which piece of it to take
  away: two clicks for one decision. As in Rhino, one click now says both,
  since where you click is on the part that goes. It goes at once, and trim
  asks again for the next part until Enter. That needed to know where a
  click lands on an object, which the selection never recorded, only what
  it hit; a viewport click now carries the point, and on a solid it is the
  face you see. A pick with no position, typed, scripted over RPC or chosen
  from the list a held click offers, still asks which piece, as before.

- **A surface with creases in it measures its true area and volume.**
  Found on the openNURBS DinerMug while chasing #34: the mug's body read
  30,852 in area against 38,845 in the render mesh Rhino stores for it, and
  the whole mug's volume came out negative. The body is one surface whose
  profile is a chain of patches meeting at creases, and OpenCascade's
  default measurement samples each face as one smooth piece; across creases
  the samples miss the short spans where the shape changes. A made-up
  surface of the same kind read 98% low as a surface of revolution and 24%
  high once converted to NURBS, with volumes off by as much as double.
  Area, volume and centroid now split a face at its creases before
  measuring, which makes each piece smooth and the measurement exact. The
  mug now reads 42,281 against Rhino's 42,256, and 112,080 in volume
  against 111,966. A shape with no crease is measured exactly as before.

- **A Rhino face that runs to a pole or round a seam keeps its area (#34).**
  Some `.3dm` files arrived with a quarter or more of their surface missing,
  with no error. Keith Sloan compared the whole openNURBS sample set against
  a face-preserving importer and found 17 files short; `v4_TreeFrog`, one
  closed 83-face solid, came in as an open surface at 76% of its area, the
  eyes gone. No face was being dropped. Three things were wrong at once. A
  loop that runs along a surface's pinched side has a trim with no 3D edge,
  which the file marks with edge index -1, and the loop builder took that for
  a trim it could not follow and handed the whole face to the fallbacks,
  which built the wrong side of it. A loop that walks a seam twice, once each
  side, cannot be rebuilt from 3D edges alone at all, and the frog's body
  skin came out at 2.5% of its size. And a watertight shell stayed open
  because its closed flag, which sewing does not always set, was trusted
  over measuring. Faces with a pole or a seam are now built from their
  trims in the surface's own (u, v), where the two sides of a seam are two
  places, settled by continuity with the trims either side; a face that
  closes on itself, like a sphere, is now a solid. TreeFrog imports as one
  solid at 100.2% of its area, the rhino logos from 69% to 96%, MatchSrf
  from 86% to 97% and DinerMug from 11% to 97%. WishBone, SaltAndPepper,
  Wheel_PG and the disk brake still read low against the other importer but
  match the render meshes Rhino stored in the file to within half a percent.
  T-Joint2 still reads 91% and is not yet explained; its files store no
  render meshes to check against.

## 0.10.4 — 2026-09-29

### Fixed

- **A SpaceMouse daemon that stops answering no longer freezes the program
  at launch.** On Linux the SpaceMouse is reached through spacenavd, and
  the program connected to it with no time limit, at startup and again
  every five seconds after. A daemon that was running but wedged, its
  queue full and nothing being accepted, made that connection wait for
  ever, so Serpentine3D hung at launch with no error, whether or not a
  SpaceMouse was plugged in. It now gives up after half a second and
  carries on without the SpaceMouse, trying again later as before.

- **Selecting by name over RPC or MCP selects every object of that name.**
  With three booths each holding a "Headset", `select(names=["Headset"])`
  took the first, and the delete after it removed one of three. A name now
  means every object that has it, an id still means just that one, and the
  two can be mixed.

- **Objects in an OBJ stay separate when they share a name.** Faces were
  gathered by name, so three headsets exported as three objects called
  Meta_Quest came back as one, and three tablets of 22 parts as 22. Every
  `o` line starts a new object whatever it is called; a `g` name met again
  inside one object still adds to that group.

- **Importing over RPC or MCP leaves the camera where the modeller put it.**
  Every import zoomed to fit, which from outside the window means someone
  else's view jumping each time an assistant adds a part. The bridge's
  import and a headless `import` keep the view; `zoom_extents` asks for the
  fit. Import from the menu, a drop or a typed command still fits the view.

- **A script adds a picture with the same inputs whatever the scene holds.**
  Picture frame asks Add/RemoveAll only when there is already a picture. A
  script can't see that, so "Add" sent into an empty scene was taken as the
  image path. With no question asked, an "Add" given anyway still means
  add, and "RemoveAll" says there is nothing to remove.

- **A picture in the model is drawn in front of what is behind it.**
  Pictures were drawn before everything else without writing depth, as
  underlays, so any surface behind one painted over it: a graphic hung a few
  millimetres in front of a wall could not be seen at all. They are drawn
  after the objects now and depth-tested, so the wall loses and whatever
  stands in front still hides them. Each sits a hair back in depth, so a
  curve traced on the picture's own plane still shows whole on top of it.

- **Snapping works with an imported mesh in the scene.** With an OBJ in the
  model and the pointer over the pane, asking for a point raised
  `'MeshShape' object has no attribute 'ShapeType'`: the snap gatherer knew
  pictures, text and point clouds by name and took everything else for a
  CAD shape. A mesh has triangles, not CAD edges, so it brings no end, mid
  or centre points of its own; the nearest point on its outline still snaps.

- **A command started over RPC or MCP that fails part-way is cancelled.**
  When one of its inputs raised, the command sat at its prompt and every
  later outside call, undo included, was refused with "Finish or cancel the
  active CAD command" until someone came back and pressed Escape. The call
  that starts a command now cleans it up when it fails. A command the
  modeller has running is still left alone: the call is refused before it
  can start anything.

- **Importing a .serp adds it to the scene instead of replacing the scene.**
  Import added every other format to what was there, and said it returned
  the number of objects added, but a .serp went through the same call and
  loaded the way Open does. Over the RPC bridge, importing a 72-object file
  into an 83-object scene left 72, none of them the modeller's; undo got it
  back. Open and Import had shared one call meaning two things, so now they
  say which they mean: Open, the template, a file on the command line, a
  script's `open` and a replayed load still replace; Import, a dropped file
  and the bridge add. A .serp comes in on layers matched by path, creating
  what is missing under the same parents, empty layers included, with its
  blocks, styles, named views and history records following its objects to
  their new ids. The scene's own units, layouts and current layer stay.
  Dropping a .serp onto the window now adds it too.

- **Held faces and edges of a solid move together, as one change.** Found
  through the band: a band across a box holds its faces and the edges
  between them, and `move` on that, or on four rim edges, did something
  wrong. The parts were moved one after another, and moving one tilts the
  faces beside it, which carries the next held part some of the way before
  it is moved its full distance again: four rim edges up 5 made a box 20
  high, six faces up 5 made a box half the size. The question is now which
  corners move, not where each part goes in turn. Every corner of a held
  face or edge moves; a face all of whose corners move is carried whole, a
  face none of whose move stays, and a face in between leans to the one
  plane through its moved and unmoved corners, or the move is refused
  rather than the face bent. Moving one face slantwise no longer leaves a
  kink in the sides. Every face held means the solid itself, for any
  transform. Turning or scaling several faces of one solid, which double
  counted the same way, is refused with a plain sentence until a set can
  be turned as one. And the gumball, which had nothing to offer several
  faces held with edges, gives them three arrows that move them as one.

- **An ellipse in a DXF arrives as that ellipse (#28).** Reported as an
  ellipse exported from Rhino not being one any more, with the tell that
  Serpentine's own DXF re-imported fine. That asymmetry was the clue: the
  exporter writes every curve as a spline through 64 sampled points, so its
  ellipse came back as an interpolated look-alike and never touched the
  code that was wrong. A DXF can say "ellipse" two ways and both were read
  carelessly. An `ELLIPSE` gives its major axis as a *vector*, and only the
  length was read, so every ellipse arrived lying flat in world XY with its
  long axis along world X, ignoring the plane it was drawn in; an
  elliptical arc arrived as a whole ellipse. A `SPLINE` keeps a conic's
  shape in its weights and its parameterisation in its knots, and both were
  dropped for an invented uniform knot vector, which left an exact ellipse
  missing itself by half a unit in ten. All four are now read as written.

- **A cutting curve that reaches a curve splits it (#32).** The sibling of
  #22, which was the same complaint about surfaces: a cutter only split the
  curve if it overran it, so the only way through was to draw it longer.
  "Exactly on" was never the failing case, and that is why it read as one.
  A truly coincident end splits, and so does one overrunning by a
  millionth; what fails is an end stopping a whisker *short*, where a gap
  of one micron was already enough while the drawing's own tolerance is a
  thousand times looser. The cutter is now stretched a little past its ends
  first, exactly as it already was for a surface, so `split` and `trim`
  treat a curve and a surface the same way. A gap you can see is still a
  gap and still refuses.

- **The transform commands reach what you are holding (#29).** Sub-objects
  could only be transformed with the gumball. `move`, `rotate` and `scale`
  asked only about held control points, so a held face, solid edge or curve
  segment was invisible to them; the command then put up its select prompt,
  and a select prompt clears the selection to take its answer, so what you
  were holding was thrown away and the whole object was transformed instead.
  A held part is now what the command is for, and there is nothing left to
  ask. A curve segment and a face of a solid can be moved, turned and
  scaled; an edge of a solid can be moved. What cannot be done says so and
  stays held, rather than doing something else to the object behind it. The
  same helper serves `scalenu`, `mirror`, `rotate3d`, `setpt` and
  `projecttocplane`, which refuse clearly for now.

- **Imported solids are no longer inside out (#26).** Properties showed things
  like `Volume: -0.041 mm³` on objects from Rhino files. A negative volume is
  what OpenCascade reports for a solid whose faces all point inward, and
  outward is also what booleans, offsets and shading read to tell inside from
  outside. Faces are rebuilt one at a time and each is oriented on its own
  evidence, so a whole sewn shell could come out consistently inside in, and
  the step that promotes a shell to a solid was not checking. Of the openNURBS
  samples, 58 of the 61 solids in `v5_disk_brake.3dm` were affected, 6 of 14
  in `v4_RhinoPhone.3dm`, 4 of 10 in `v5_clip.3dm` and the one in
  `v5_ring.3dm`; now none are. Only the orientation changes: area, bounds and
  face count are identical, and import takes no longer, since which side is
  outside is settled by classifying a point rather than integrating a volume.

### Added

- **Right-click a layer to move the selection onto it (#27).** With
  objects selected, the Layers panel's right-click menu offers to put them
  on the layer under the pointer. The entry says what it will do, "Move 3
  objects to Walls", counting only the ones not already there; it is
  always present so it can be found, and greyed when there is nothing it
  could do. One undo step, and the selection is left as it was.

- **Ctrl+Shift and a band hold faces, edges and segments (#30).** The
  chord that clicks one part at a time now sweeps them up by the band-full:
  a row of edges, or the segments down one side of a drawing, in a single
  drag instead of a click each. A window, dragged left to right, holds a
  part only when all of it lies inside. A crossing band, dragged right to
  left, holds whatever it touches, and touching is measured rather than
  guessed from the ends: a long edge passes through a small band with
  neither end inside it, and a band dropped in the middle of a big face has
  no corner inside it at all, and both count. Like the click, it adds to
  what is held, takes no objects, and finds no faces in a wireframe view.

## 0.10.3 — 2026-09-19

### Fixed

- **A point in a Rhino file arrives, and cannot poison the session (#10).**
  A `.3dm` point object had no branch in the importer, so it converted to
  nothing. A visible one was dropped in silence. A hidden one was worse:
  hidden objects are imported as a promise to convert later, so the scene
  gained an object whose geometry never appeared, and the next thing to ask
  for its bounds answered `TypeError: AddOptimal_s() ... Invoked with: None`
  and kept doing so until the program was restarted. `v4_Wheel_PG.3dm` from
  the openNURBS samples is one such file. Points now convert, reading the
  scene survives an object that turns out to be nothing, and asking for the
  bounds of nothing says so in words rather than in the kernel's.

### Added

- **Open Mica spatial session records.** Mica `.serp` files now open as coloured
  point clouds with camera routes. Untracked poses break the route, uncertain
  spans appear as orange dashed segments, and save/reopen does not duplicate the
  derived curves. Point-cloud Properties presents heuristic surface support,
  camera/scale provenance, reconstruction backbone and producer limitations.

## 0.10.2 — 2026-09-19

### Fixed

- **Holding an edge is as quick as holding a face.** Ctrl+Shift-clicking an
  edge took four and a half seconds on an ordinary NURBS assembly, while
  holding a face of the same solid took fourteen milliseconds. The fillet
  handle points away from the solid, and it asked for the solid's exact
  centre of mass to work out which way that is. Integrating that over real
  NURBS geometry costs a few hundred milliseconds, the answer was not
  remembered, and a frame asks for the handle about thirty times. The middle
  of the object's bounds says the same thing and is already known, and the
  answer is now kept between the questions one frame asks, as the face and
  segment handles already did. 4438ms to 13ms.

- **A click selects what you can see.** Clicking between two parts of a
  shaded assembly picked a different part entirely every few clicks, one
  nowhere near the cursor. An object counted as hit when any of its edges
  passed within the pick radius of seven pixels, and an edge hit was biased
  slightly nearer so a curve drawn on a surface stays clickable. On a solid
  that reached seven pixels past its own outline, so a solid whose edge ran
  near the cursor and sat nearer the camera took clicks aimed at the surface
  visible behind it. On one sample assembly, 21% of the pixels over a visible
  surface selected something else; now none do. An object drawn with shaded
  faces is picked by its faces, and since its edges are drawn on its own
  surface, clicking an edge still selects it. Curves, which have nothing but
  edges, and wireframe, which draws no faces, are unchanged.

- **Selecting a solid is no longer a wait.** Clicking one took about half
  a second on an ordinary NURBS drawing. The repaint is 6ms and the hit test
  under 1ms; the rest was Properties integrating the exact volume and surface
  area of whatever had just been picked, on the interface thread, before the
  click could finish. One solid of the openNURBS clip model costs 86 to 486ms,
  and it was paid again on every click, even for an object measured moments
  earlier. The measurement now waits until the selection has been still for
  150ms and is remembered until the drawing changes, so clicking through a
  model measures nothing you pass over and going back to something measured
  earlier is free. The numbers are unchanged, and everything else about the
  object still appears at once. Selecting a different solid went from 466ms
  to 16ms, and re-selecting one from 116ms to 28ms.

- **Rhino files whose faces have a seam no longer hang the import (#10).**
  A .3dm face is now trimmed by the loops the file itself carries, which
  name the edges the boundary runs along and which way round. The importer
  used to work them out instead, by projecting nearby edges onto the face's
  surface and joining whatever stuck into a closed wire; a seam is walked
  twice, once each way, so that wire could never close and the face fell
  through to splitting the whole untrimmed surface by every edge crossing
  it and asking the render mesh which pieces were real. That cost seconds
  per face. Of the openNURBS sample models, six reportedly hung or timed
  out; all six now open, five of them in under 17 seconds. `v5_ring.3dm`
  went from 89 seconds to 4, and `v4_Gear.3dm` from over 3 minutes to
  under 1 second, with identical geometry. The old
  reconstruction stays as the fallback for faces whose loops cannot be
  followed.

## 0.10.1 — 2026-09-15

### Added

- **The gumball takes hold of a curve segment (#25).** Ctrl+Shift-click one
  segment of a polyline or polycurve and the whole gumball stands on it:
  move, turn or scale the segment and the segments either side stretch to
  stay attached, so dragging one side of a rectangle resizes it. Delete with
  a segment held takes that segment out: a side out of a closed curve opens
  it, and a middle segment out of an open one leaves the runs either side as
  separate curves. A held edge of a solid is still the fillet handle.

### Fixed

- **A dropped file we cannot open says so (#21).** Dragging a DWG onto
  the window did nothing at all, with no message, because the drag was
  refused before the drop could be answered. A drop of local files is
  now taken: whatever can be imported is, and anything that cannot is
  named along with the reason and the formats Import does read. A DWG
  is told to come back as DXF, which every program that writes DWG can
  also write. Serpentine3D still does not read DWG itself.

- **A cutting curve that reaches the edge splits the surface (#22).** Split
  and Trim on a surface or solid only worked when the curve overlapped the
  edges; one snapped so its ends sat on them did nothing, because a snapped
  end lands a hair inside and the splitter found no crossing. The cutter is
  now stretched a little past its ends (100 tolerances, or a thousandth of
  the object's size) before it is swept into the cutting tool.

- **Trim trims (#23).** After the cutters and the object are picked, each
  click on a piece removes it at once and the prompt comes back for the next,
  as in Rhino; Enter or Escape ends the command keeping what was trimmed.
  Before, the pieces only went after a further Enter, and Escape at that
  step left the object merely split. A trim with no piece clicked leaves the
  object whole, and only the pieces can be clicked, never the cutters.

- **Converting text to geometry is one visible step (#24).** Selecting
  editable text no longer shows a greyed "Convert to geometry" button that
  does nothing; the button appears once Curves, Planar surfaces or Solid is
  chosen under Output, and reads "Convert to curves" (or surfaces, solid).
  Tooltips now say how Look at text differs from Zoom Selected.

## 0.10.0 — 2026-09-13

### Added

- **Layout placement, transforms and snapping.** Drop pictures, DXF and SVG
  onto sheets; pictures support direct selection and transforms. The paper
  gumball has a compact rotation arc, Alt-rotate copies, and Shift-pad scaling
  applies to paper geometry and pictures. Point commands share direction locks,
  Ortho and grid spacing. Detail starts with two corners and live contents,
  with optional View, Scale and Fit settings; view and scale remain editable in
  Properties. Paper geometry, annotations, detail frames and the page itself
  offer object snaps with visible markers.
- **Gumball copy and two-axis scale gestures.** Alt-drag a layout gumball
  arrow or plane pad to move a duplicate while leaving the source in place.
  Shift-drag the pad on layout text to scale it uniformly about its visible
  centre. The same Shift-pad gesture scales model objects equally along the
  pad's two coloured axes while preserving the axis normal to the pad.
- **Direct text editing and 3D lettering (#18).** Place a note or model label,
  then type directly beside it in the drawing—no text dialog. Content, installed
  font families and styles, physical letter height and alignment stay live in
  Properties and on the rendered lettering. Click back in the drawing to
  commit and close the inline editor. Model text can sit on the CPlane, a
  selected planar face or the
  view plane; **Look at text** temporarily faces awkward lettering toward the
  camera. Keep words editable or create grouped curves, planar surfaces or a
  capped solid at a chosen depth. Smooth outlines preserve letter holes, and
  placement, conversion, saving and recovery remain undoable. Editable model
  text and layout notes offer clean snaps at their insertion point, bounds,
  edge midpoints and centre for drawing and Move. Layout snap markers and
  selection rectangles share the same visible bounds and remain legible on
  pale paper; both follow the height resolved from named annotation styles.
- **Import E57 point clouds (#15).** Open, import or drag in `.e57` scans with
  their names, registered positions and RGB colours. Cartesian and spherical
  coordinates convert from metres to model units; invalid points are omitted.
  Imported scans remain separate point-cloud objects and persist in `.serp` files.
- **Snap to individual point-cloud samples (#14).** The Point object snap
  uses each sample’s actual 3D position while drawing, with a persistent
  toggle in the snap bar, settings and `osnap` command.
- **Import images as pictures (#17).** Choose JPG, JPEG, PNG or WebP through
  File > Import, or drag them onto a viewport, then place the picture by its
  corners with a translucent image preview. Pictures preserve aspect ratio and
  transparency, can be selected, transformed and deleted with Undo, and travel
  inside the saved drawing. Split and Trim cut picture regions without stretching
  their image content, including diagonal cuts and holes. Multiple dropped images
  are placed in sequence.
- **Drag files into the app to import them (#16).** Drop one or more files
  onto the window or a viewport using any format offered by File > Import.
  Imports retain progress, cancellation and Undo; source files stay in place.
- **A bottom workspace for commands, scripts and the assistant.** Command
  history stays visible beside optional resizable panes, with model/layout
  tabs above them. An explicit Command / Ask AI switch routes the shared
  input and keeps separate drafts. Pane arrangements are remembered.
  The input occupies one row, script controls share the file-tab row, and
  the assistant's model and settings share one header. Routine hints live
  in tooltips; preview controls appear when relevant. Minimal outline icons
  identify AI, scripts and commands, with a subtle custom script-tab close
  button and consistent hover and selected states.
- **Connect an assistant from the workspace.** Compact connection cards
  offer a ChatGPT account through Codex, local models through LM Studio,
  and OpenAI or Anthropic API keys. Model discovery and sign-in remain responsive, and
  connection setup preserves drafts until Send. Account tools operate on
  real geometry through the same command history, cancellation and Undo
  path as other assistants. ChatGPT credentials remain managed by Codex;
  disconnecting Serpentine leaves the shared account signed in.
- **Local assistants through LM Studio.** Assistant settings discover local
  models and their capabilities, alongside the existing Anthropic provider.
  Streamed tool calls operate on real geometry and identify their actions
  in command history. Pending CAD prompts are preserved, and provider
  errors and cancellation keep completed operations in the conversation.
- **MCP shares the workspace.** External agents identify their operations
  and errors in command history, respect pending modelling prompts, and can
  hand off unexecuted Python drafts with `serp_prepare_script`. Assistant
  setup supplies copyable client configuration. The installed app supports
  `--mcp` to run the stdio server without opening a window.
- **A Python script editor with geometry previews.** Edit and save `.py`
  files, start from bundled examples, or open an assistant-prepared draft.
  Run stages changes on a worker; Keep commits them as one undoable change,
  and Discard leaves the document untouched. Reruns replace the script's
  previous outputs, and open drafts recover after a normal app close. Tab
  closing offers Save, Discard or Cancel for unsaved code.
- **Display settings in viewport dropdowns.** Surface edges, isocurves,
  and display mode are accessible from each viewport title. The controls
  stay bound to that viewport and free the former permanent Display dock.
- **File commands open a file picker.** `open`, `import`, `save`, `export`,
  `pictureframe`, the sheet exporters, viewport capture and turntable capture
  now open an appropriately filtered chooser when they reach the filename.
  Append `--headless` to a command to keep the typed path prompt for scripts
  and unattended workflows; API and MCP command calls do this automatically.
- **Reference images travel with the drawing.** `pictureframe` embeds the
  original encoded image in the `.serp` archive, so moving the drawing or
  deleting the source image no longer leaves an empty frame. Existing files
  that refer to an external image path still open as before.

### Fixed

- **Windows assistant connections close cleanly.** Codex command wrappers
  release their child processes on disconnect and application exit; desktop
  launch also finds conventional per-user command-wrapper installations.
- **Protect new picture and text data from older readers.** Drawings using
  editable text, formatted notes or picture objects require 0.10.0 when saved.
  Plain CAD and point-cloud-only files retain their earlier format versions.
- **Joined extrusion profiles retain every edge (#11).** Join connects
  curves and offset wires regardless of selection order, and rejects
  disconnected selections without discarding pieces. Cap no longer duplicates
  flat walls or loses disconnected capped components; select adjoining
  extruded walls, Join them, then Cap to close their planar openings.
- **Point snapping also controls standalone Point objects.** They no longer
  snap through the End toggle when Point is off; End continues to control
  actual curve endpoints.
- **Object-snap changes reach every drawing pane immediately.** Switching
  a snap type or the master toggle while drawing in Top, Front, Right or
  an extra viewport updates the live line and its next pick. The snap bar,
  settings and `osnap` command now use the same state in every pane.

## 0.9.1 — 2026-09-08

### Fixed

- **Windows startup no longer forces the Linux EGL backend.** The GLX/EGL
  probe added in 0.8.2 now runs only on Linux. Windows keeps its native WGL
  backend, fixing the packaged application's `NoneType` exception while
  importing `OpenGL.platform`. macOS also keeps its native backend.
- Regression coverage checks Windows and macOS backend selection, explicit
  user overrides, and Linux GLX/EGL matching.

## 0.9.0 — 2026-09-08

### Changed

- **The point-cloud session format now carries its release contract.** Native
  `.serp` version 3 files declare `requires: "0.9.0"`, matching the Mica
  session-record specification and the Serpentine3D release that owns the
  format. Drawings without point clouds, trajectories or session data still
  use version 2 and remain compatible with older releases.

## 0.8.4 — 2026-09-08

### Added

- **The gumball can be aligned to the world, the CPlane or the object.**
  A small tag on a leader off the gumball opens a menu with the three.
  Whole objects follow the CPlane as they always have; a held face or
  edge follows itself. Under world or CPlane axes a held face still does
  everything: an arrow along a leaning axis lifts the face by the part of
  the drag along its normal and slides it by the rest, a ring tilts it
  about the axis laid into its plane, a scale box tapers it along that
  line, and the extrude box only appears on an axis that runs straight
  out of the face. The colours say whose axes they are: red, green and
  blue match X, Y and Z under every alignment, including the face's own.
  The choice is remembered.
- **Every handle on a held face does something.** The 0.8.3 gumball hid
  the handles that could not change a plane. They are back, and they
  follow the rule a person dragging a face expects: the face's edges go
  with it and the faces beside it lean to keep hold of them. The arrows
  and pads in the face's plane slide it, so a box shears; the scale boxes
  taper it, so a box becomes a truncated pyramid (Shift tapers every
  way); a pad drag that also lifts the face does the lift first. The
  arrow along the normal still moves the face with its neighbours
  stretching, since that also works beside curved faces, and the box on
  it still extrudes. Only the ring about the normal and the scale box
  along it are left out, because a plane spun or stretched along its own
  normal is the same plane.
- **Point clouds.** A scan opens as one object of a new kind, `pointcloud`:
  a `.serp` version 3 file (the Mica session record — points in binary
  members under `blobs/`, camera trajectories and the session record as
  JSON beside them) reads and writes back unchanged, and `.ply` imports and
  exports. Points draw in the scanner's colours from one buffer on the card,
  culled by their box and anchored far from home like a mesh; a click on the
  points selects the cloud, the Properties panel says how many points and
  how big a box, and `count` reports points. When the visible scans add up
  to more than the point budget (Options > Display, two million by default)
  the finest level goes first, then the middle one, and the status line
  says so. `pointcloud` has `info` and `subsample`; `selpointcloud` picks
  them. A file written for a newer Serpentine3D is refused by name ("This
  file needs Serpentine3D 0.8.4 or newer") instead of a traceback, and a
  drawing without scans still saves as version 2, so older installs never
  notice. Formats with no room for points (STEP, OBJ, glTF, ...) leave them
  out and say so.

### Fixed

- **Held-face edits keep the face together.** Moving or rotating a planar
  face now transforms that face as one piece and rebuilds its neighbours to
  meet the new boundary, instead of changing the selected face's trimming.
- **Fast held-face drags keep the gumball attached.** If the kernel rejects an
  intermediate transform, the gumball stays at the last position whose shape
  was accepted instead of moving away from the selected face.
- **Extruding nested curve profiles preserves their holes.** Inner profiles
  are assigned to the containing outer profile before extrusion, so nested
  outlines produce the intended voids.
- **The AppImage validates its bundled kernel before replacing the installed
  copy.** The build pins the compatible OCP release, rejects stray packages,
  and imports the packaged application in a headless self-check.

## 0.8.3 — 2026-09-03

### Added

- **A held face or edge gets a whole gumball.** Asked for by a user:
  Ctrl+Shift-click a face and the gumball shrank to one arrow. A flat face
  now gets the arrow, two rings and the filled box. The arrow moves the
  face and lets the faces beside it stretch to meet it, so a chamfer stays
  a chamfer and a leaning wall keeps leaning; the rings tilt the face about
  its own edges (a lid propped open, a draft angle; Shift snaps to 15
  degrees); the box, or Ctrl and the arrow, extrudes it with new walls on
  the old outline. A held edge keeps its fillet arrow and gains an arrow
  along each face it sits between, which moves the edge and lets that face
  lean to keep hold of it: lift the top-front edge of a box and the top
  tilts while the front just gets taller. Typed values work on all of them,
  and a drag the kernel cannot build keeps the last good shape.
- **Getting at the object behind the one in front.** A click has always
  taken the nearest thing under the cursor, so an object inside or behind
  another one could only be reached by hiding whatever was in the way. Hold
  the left button still for a moment, or Alt+click if you already know what
  you are after, and everything under the cursor is offered as a short list
  instead, nearest first, each row carrying the object's colour, its name
  and its kind. Pointing at a row lights that object in every pane, so you
  can see which one you are about to take; the arrow keys walk the list,
  Enter picks and Esc cancels. A plain click is unchanged, and a hold over
  a single object still just picks it.
- **`arraypath` turns the copies to follow the path.** It used to translate
  and nothing else, so a row of chairs set out along a curving path all
  faced the way the first one did, and a bolt arrayed around a bent pipe
  went on pointing at the ceiling. There is now an Orientation option with
  Rhino's two answers and the old behaviour: *Freeform* turns each copy with
  the curve in all three axes, *Roadlike* swings it round to follow the path
  in plan but keeps it standing upright, and *None* is the plain translation
  that was there before. Freeform is the default.

  The frames come from `geometry.sample_curve_frames`, which is a
  rotation-minimising frame rather than the textbook Frenet one: Frenet's
  normal points wherever the curve is bending, so it is undefined on a
  straight stretch and flips end over end at an inflection, and every copy
  standing on it somersaults at that point. Roadlike's idea of up is the
  construction plane you are working on, so an array laid out in the Front
  pane stands on that plane rather than on the world's floor.

- **A clipping plane shows which way it faces.** Asked for by a user. A
  clipping plane is a rectangle, and a rectangle looks the same from both
  sides, so nothing on screen said which half of the model the plane was
  about to take away: you found out by dragging something across it and
  watching the thing vanish. There is now an arrow at the middle of the
  plane pointing along its normal, at the half that goes. It turns when you
  turn the plane, it is a fixed size on the glass so a plane at the far end
  of a big model stays readable, and a paused plane keeps a fainter one,
  because deciding which way round a plane goes is mostly something you do
  while it is switched off. The arrow and the cut are read from the same
  place, so they cannot come to disagree.

- **Delete takes out a face you are holding.** Asked for by a user:
  Ctrl+Shift-click a face and press Delete, and the face should go. Holding
  a face was already how you aim `pushpull` and `extractsrf`, so Delete
  ignoring it and asking you to pick a whole object instead was the odd
  behaviour, not the request. A solid that loses a face becomes an open
  shell, which is the point of doing it: it is how you get at the inside of
  something, or lift a lid off to put it on a different shape. The command
  line says which objects stopped being closed, since that is what changes
  what you can do with them next. Delete already worked this way for held
  control points; this is the same rule applied to the other thing you can
  hold.

- **`rotate3d` lets you drag the angle.** Asked for by a user: it would be
  much more usable if the mouse set the angle, the way plain `rotate`
  already does. It asked for the two points of the axis and then demanded a
  number, so you had to know the answer before you started. It now asks for
  a reference direction and for where that direction should end up, turning
  the objects live as you swing the second pick round. Typing an angle
  still works: the reference prompt takes a bare number, so the old
  keystrokes are unchanged.

  The angle is measured square to the picked axis rather than between the
  raw picks. `rotate` can skip that step because it turns about the
  construction plane normal and its reference points are picked on that
  plane, so they are already square to it. rotate3d's axis runs anywhere,
  so a reference point picked well along it is mostly naming the axis
  itself, and without projecting that part out a full quarter turn would
  report as a fraction of a degree.

### Fixed

- **Deleting the curves `make2d` drew no longer kills a viewport.**
  Reported by a user: select the drawing, press Delete, and one of the four
  panes stops redrawing for the rest of the session while the other three
  carry on. The cause is nowhere near `make2d`. A single object can hold
  many separate curves, and the gumball asks, once per axis and from inside
  the paint, whether pulling them along that axis would sweep out anything
  worth an extrude handle. That question was only ever answered for one
  curve, so on a bundle of them it raised "Not a curve", the error came out
  through `paintGL`, and the pane was finished.

  Both halves are fixed. The geometry now asks each curve in the bundle
  separately, so the answer is honest for exploded linework and imported DXF
  drawings as well. And the gumball treats a shape it cannot measure as
  extrudable and draws the handle anyway: being wrong about a handle costs
  one box that does nothing, and being wrong the other way costs a viewport.

## 0.8.2 — 2026-09-03

### Fixed

- **The app starts on Wayland.** Reported from Manjaro/KDE on an RTX
  3080: the welcome window came up over a stream of
  `QEGLPlatformContext: Failed to create context: 3009`, and New Model
  did nothing. Two assumptions that only ever held on X11's GLX. The
  first was the surface format, which asked for an OpenGL 3.3 core
  profile without saying it meant desktop OpenGL; on EGL that leaves Qt
  binding OpenGL ES, which has no core profile, so every context was
  refused with EGL_BAD_MATCH, ours and the one Qt's own window backing
  store needs. The second was PyOpenGL, which chooses GLX or EGL by
  reading the session type while Qt chooses by asking the driver, and
  when the two disagree PyOpenGL cannot see the context it has been
  handed and the viewport's first drawing call fails. It is now asked
  of Qt and told to PyOpenGL rather than guessed twice, which also
  covers the reverse mismatch, a Wayland session that falls back to
  XWayland and GLX.

## 0.8.1 — 2026-09-02

### Fixed

- **The gumball and friends hold still far from the origin too.** The
  0.8.0 follow-up fix anchored the geometry, but everything drawn over
  it, the gumball, the control-point display, the rubber band, ghosts,
  curvature combs, direction arrows, image planes and the grid of a
  far construction plane, still went to the GPU absolute and trembled
  against the now solid model. Overlays redraw every frame, so they
  all share one anchor now: where the camera is looking. Near the
  origin the frame is bit-for-bit what it was.

- **A picked edge is drawn wide enough to actually see.** The
  highlight was there all along, but it asked `glLineWidth` for its
  pixels and plenty of drivers cap lines at one, so the pick came back
  as a gold hairline. It now goes through the same screen-space wide
  line shader the object edges already use, gold over a dark rim like
  the control-point markers, on every driver and in details on sheets
  as well. Reported by Lourenço.

- **A live fillet drag no longer lights up a random edge.** Dragging
  the gumball's fillet handle rebuilds the solid on every mouse move,
  and the picked edge's index then names some unrelated edge of the
  new topology, so the highlight wandered while you dragged and could
  stay on the wrong edge after. The highlight now goes quiet for the
  object being rebuilt, in every pane, until the drag settles; the
  growing fillet is the feedback. Push/pull and multi-face drags had
  the same latent wander and are covered by the same flag.

- **Zoom Selected reaches what you are holding.** Pick a control
  point (or an edge, or a face) and ask for Zoom Selected, and the
  command said "Nothing selected": it only ever asked about whole
  objects. A held sub-object now counts, framed together with any
  objects selected beside it, and `zoom` opens on Selected when one is
  held. A single point has no size, so the camera stands off it the
  way it already did for point objects. Control points follow the
  gumball's rule: only points a pane is showing are held.

- **Geometry far from the origin holds still while you orbit.** The GPU
  works in float32, whose grid is 8mm wide at 100,000 units, and both
  the vertices and the one camera matrix were handed over absolute, so
  the world-to-eye subtraction happened in float32 and re-rounded every
  frame the camera moved: a georeferenced survey swam on screen while
  standing perfectly still. Far geometry now goes to the GPU relative
  to an anchor near it, and the anchor is folded back into the matrix
  in double precision, where the subtraction is exact, just before the
  cast. Everything rides along: shading, clipping planes, the ground
  shadow, dashed linetypes, sub-object highlights, point markers,
  details on layouts, and the PDF's raster fallback. Scenes near the
  origin keep the exact single-matrix path they always had.

## 0.8.0 — 2026-09-02

### Added

- **A section cut is hatched by what it cut through.** A detail with a
  section on it drew every cut face the same, so a drawing of a concrete
  wall with a steel pipe through it read as one material. The cut now
  carries the object it came from, and each face is drawn in the hatch
  of that object's layer: cross for the concrete, solid for the steel,
  plain lines for a layer that says nothing. Solid is a flood and not a
  line pattern, so a cut face keeps its bores open where a set of lines
  could not. Screen and plot ask the same two functions, so the sheet
  and the PDF cannot disagree. Clicking a cut face with `hatch` in
  Region mode opens the prompt on the material that was cut, so
  dropping a real hatch into a face does not quietly change what the
  face is made of.

- **A layer says what its material is hatched with.** A drawing is read by
  its fills, and what a thing is made of belongs to the layer rather than to
  the afternoon it was drawn on. Set Concrete to cross once and the `hatch`
  command opens on cross every time it is drawn on Concrete, in Corners mode
  and in Region mode, so hatching a wall is a click and an Enter. It stays a
  prompt, so the one region in another material still gets what you type.
  Set it from the Layers row menu, on every picked layer at once, or with
  `layer` and its new Hatch action. A layer that says nothing leaves the
  command where it was, on lines.

- **`section`: draw a line across the model and get the cut back.** Pick
  the objects, then the two points the saw goes through. The plane stands
  on that line and leans with the construction plane, so the same two
  points cut vertically in Front and horizontally in Top. A solid gives
  back the filled face rather than its outline, which is what a section
  drawing shows and what a hatch will need: a pipe cut across stays a ring
  of wall with a bore down the middle instead of reading as two unrelated
  circles. A surface has no inside, so it gives the curve. Everything
  lands on a `Sections` layer, and the objects you picked are left alone.

### Fixed

- **A hatch over a section leaves the holes in it empty.** A cut through
  a pipe is a ring of wall with a bore down the middle, and hatching it
  as one outline filled the bore in, so the drawing said "bar" where the
  model said "pipe". A detail's section cut now comes back as regions,
  the ring around the outside plus whatever is punched out of it, and
  `hatch` in Region mode picks that up when you click on the wall. The
  screen and the plot used to work the hatching out separately and could
  disagree about the same cut; they now ask one function, so what you
  see on the sheet is what comes out of the PDF.

- **The Layers panel is as wide as its columns need, not as wide as our
  own font wanted.** The panel opens at a set width and the layer name
  takes whatever the four narrow columns beside it leave, so on a machine
  whose sans-serif is wider than the one this was measured on there was
  nothing left and the layer you draw on read `Defa...`. The panel now
  says how many pixels short it is and the window hands them over. A width
  you have set yourself is left alone.

## 0.7.3 — 2026-09-01

### Added

- **Sublayers.** A layer can now live under another layer, as deep as you
  like. `Walls` holds `Interior` and `Exterior`, `Exterior` holds
  `Cladding`, and the layers panel draws each one indented under its
  parent with a triangle to open and close the branch. The `↳` button
  below the list makes a new layer under the one you have picked, and a
  layer can be dragged onto another to move it, along with everything
  under it. The `↰` button beside it takes the picked layer back out
  again, one level at a time, and a right-click on a row offers the same
  move by name ("Move out of Walls") along with "Move to the top level"
  for a layer buried deeper. Switching a parent off takes its whole branch
  off the screen and locking a parent locks the branch, while each layer
  keeps its own switch: a child under a switched-off parent reads greyed but
  is still set to on, so switching the parent back on brings the branch back
  the way you left it. Deleting a parent deletes the branch and moves the
  objects to Default. Requested by Lourenço Vaz Pinto.

- **The layer tree is on the API too.** `scene_info` reports each layer's
  `path` and `parent`, plus `shown`, which is whether the branch above it
  lets it onto the screen as against the layer's own switch. The `layers`
  call takes a `parent` to make a sublayer with, and a layer can be named
  by its path, so an assistant asked to work on `Walls::Interior` no
  longer has to guess which Interior was meant. Same on the MCP server.

- **A layer tree is saved and loaded.** Both `.s3d` and `.3dm` carry the
  tree. On the way out to Rhino a layer is written with its parent and
  with the visible and locked switches Rhino keeps for a layer of its own,
  so a branch you switched off there comes back switched off here.

- **Layers move up and down the list.** Two arrows under the list move the
  picked layer, so the layers read in the order the drawing wants rather than
  the order they happened to be made in. A layer moves among its own siblings
  and takes its branch with it, so one press steps over a whole branch;
  several picked layers travel as a block and stop as a block at the end of
  the list; one press is one undo, and a press that can move nothing costs
  none. The order is written into both `.s3d` and `.3dm`, the Default layer
  included. Requested by Lourenço Vaz Pinto.

- **Layers can be dragged where they belong.** Dropping a layer on another
  one has always put it inside; dropping it between two rows now moves it
  there, and dropping it above the first row or below the last takes it to
  either end. That is also the way back out of a branch: drag a sublayer into
  the gap between two top-level layers and it leaves the branch and lands in
  that gap. A line shows where the layer would land, indented to the level it
  would land at, so a drop beside a branch reads differently from a drop into
  it. The quarter of a row at each end means beside it and the half between
  them means inside it, rather than the two pixels Qt offers. Several layers
  dragged together land in the order they were in, and one drop is one undo.
  Requested by Lourenço Vaz Pinto.

### Fixed

- **`Walls::Interior` and `Roof::Interior` no longer collide on import.**
  Reading a `.3dm` looked only at a layer's own name, so two sublayers
  named the same under different parents landed on one layer and the
  objects of both were merged onto it. An imported layer is now matched by
  its full path, and the parents it hangs from are made as it goes, with
  the colour, print width and switches the file gives them. Reported by
  Lourenço Vaz Pinto.

### Changed

- **The layer you draw on is chosen with a double-click.** A single click
  on a layer's name used to make it the current layer, so clicking three
  layers in turn to switch them off left the last one current and the next
  curve landed there. A click now only picks the row; a double-click on
  the name says which layer to draw on. Renaming a layer, which that
  double-click used to do, is on the row's right-click menu, and the
  buttons under the list are grouped by what they do: the two that make a
  layer, the one that moves it, the one that deletes it. Reported by
  Lourenço Vaz Pinto.

- **The + button makes a layer beside the one you picked.** It used to add a
  top-level layer at the bottom of the panel however deep the picked row was,
  so pressing it with a sublayer picked gave that layer an uncle rather than
  a sibling, nowhere near the row being looked at. The new layer now lands
  directly under the picked one, at the picked one's level: `+` makes a layer
  beside it, `↳` makes one inside it. With nothing picked it still goes at
  the end of the top level. Either button leaves the new row picked too, so a
  second press works from the layer just made and a name typed straight away
  lands on it. Reported by Lourenço Vaz Pinto.

## 0.7.2 — 2026-09-01

### Added

- **Space is Enter at the command line.** Type `line` and press Space and
  the command starts; type a point and Space commits it; Space on an empty
  prompt repeats the last command, all exactly as Enter does and as Rhino
  does, so one hand can stay on the mouse. While a command is asking for
  text, a layer name say, Space is still a space, so "Ground floor" can be
  typed. Requested by Lourenço Vaz Pinto.

- **The right mouse button orbits, out of the box.** Rhino's chords on the
  orbit button are now Serpentine's: drag orbits, Shift pans, and Ctrl
  zooms, dragging up to come closer. Ctrl+Shift orbits from anywhere,
  including a parallel view, where a plain drag pans. The Preferences page
  now says which button Rhino uses instead of claiming the middle one is
  the Rhino default; anyone who chose the middle button keeps it. A
  right-click with no drag is still Enter. Requested by Lourenço Vaz Pinto.

- **Layer linetype and print width are drop-downs.** The Type cell offered
  its options one click at a time, each click rolling on to the next
  linetype with no way to see the list, and Print was a bare box to type
  into. Both now open a list: every linetype for Type, and Default plus
  the standard pen widths (0.13 to 1.0 mm) for Print, which still takes a
  typed width such as 0.42. A single click on Type no longer changes
  anything. Requested by Lourenço Vaz Pinto.

- **Several layers can be switched off at once.** The layers panel takes a
  Ctrl- or Shift-click selection, and the on/off box of any selected layer
  applies to all of them, as one undo step and one redraw. Clicking a box
  leaves the selection as it was, so the next click switches the same
  layers back on, and a Shift-click picks the range from the layer you
  last clicked, not from the top of the list. Requested by Lourenço Vaz
  Pinto.

- **A detail's scale is set in the Properties panel.** Pick a detail on a
  sheet and the panel shows it as a detail, with its frame size and a Scale
  drop-down of the scales an architect draws at, 1:1 to 1:200, that also
  takes a typed 1:75. A scale that makes no sense is refused and the
  control goes back to the real one. `detailscale` still works. Requested
  by Lourenço Vaz Pinto.

### Fixed

- **`isolate` on a big file no longer crawls.** Hiding, showing, locking,
  grouping, restyling or re-layering many objects at once told the viewport
  about each object separately, and the viewport rebuilt everything it
  draws each time, so isolating one object among three hundred rebuilt the
  scene three hundred times. Every command that changes many objects now
  reports once for the lot: `isolate`, `unisolate`, `hide`, `show`, `lock`,
  `lockother`, `unlockall`, `group`, `ungroup`, `changelayer`, `linetype`,
  `matchprops`, `material` and the draw-order commands. Reported by
  Lourenço Vaz Pinto.

- **Enter in a Properties field no longer runs the last command.** Type a
  new name for an object, or a scale for a detail, and press Enter, and the
  edit was applied and then the last command started again on top of it,
  because an Enter that nothing consumed fell through to the command line's
  "Enter repeats the last command". A field keeps its Enter now; the command
  line and the viewport still repeat.

- **Two crashes in the layers panel.** Renaming a layer by double-clicking
  its name, and clicking its on/off box, could each delete the row Qt was
  still holding and take the app down with it; the panel now finishes
  handling a click before it redraws.

- **The layers panel fits the space it is given, and its drop-downs can be
  read.** Adding the Type and Print columns had made the tree wider than the
  panel column a fresh window gives it, so Print sat off the right-hand edge
  behind a sideways scrollbar and Type was cut in half. The layer name column
  now takes whatever room is left over and the other four keep the width
  their content needs, so all five are on screen at any panel width. The
  Type and Print drop-downs open at the width their own list needs rather
  than the width of the cell, where "Continuous" came up as "Contin", and
  stay inside the panel when there is nothing to their right.

## 0.7.1 — 2026-08-18

### Added

- **A layer carries a print width and a linetype you can set in the panel.**
  The layers panel grows a Print column and a Type column: Print is the pen
  width in millimetres a layer plots at, blank for the device default, and
  Type cycles the layer's linetype. A detail on a layout now plots each
  layer's edges at that layer's width, in PDF and in DXF, rather than the one
  width every line used to get. The on-screen weight is untouched, so nothing
  looks different in the viewport, and the width round-trips through a .3dm as
  Rhino's PlotWeight. Requested by Jonas Pedrotti.

- **`mergeallcoplanarfaces` tidies a polysurface after a boolean.** A union
  of two boxes side by side leaves each spanning side split into two
  coplanar strips, so the result has ten faces where six would do.
  `mergeallcoplanarfaces` (alias `mergeallfaces`) fuses coplanar neighbours
  and drops the seam edges with them, so the box reads as a box again. This
  is Rhino's MergeAllCoplanarFaces. The volume does not move, and an object
  with nothing to merge is left alone. Requested by Jonas Pedrotti.

- **`join` works on surfaces, not just curves.** Pick two surfaces that
  share an edge and `join` (alias `j`) now stitches them into one
  polysurface, exactly as it always has for curves. Surfaces that close up
  a volume between them, the six faces of a box for instance, come back as
  a solid rather than a hollow shell. Surfaces that touch nothing are left
  where they are, and the command says so instead of quietly bundling them
  together. Requested by Jonas Pedrotti.

### Fixed

- **A boolean that cuts a solid in two now gives you two objects.** Saw a
  bar in half with `booleandifference` and Serpentine kept it as one: one
  name in the layers panel, one gumball sitting in the gap, and both halves
  moving together. The kernel was never confused, it handed back a compound
  with a solid in it per piece, but nothing downstream looked inside. Now
  each loose piece is its own object, the first one keeping the original's
  id so its name, its layer and anything built from it survive the cut.
  Union and intersection do the same, so unioning two solids that never
  touch leaves two objects rather than one. Anything still joined is left
  alone, including a solid with a void in it, which has a second shell but
  is emphatically still one object. Reported by Jonas Pedrotti.

- **`explode` on a severed solid gives you the pieces, not the faces.**
  A bar cut in half exploded into twelve faces rather than the two bars,
  because the shape was asked what kind of thing it was before it was asked
  what it held. Compounds of curves exploded into nothing at all, and now
  come apart properly too.

- **Text files are UTF-8 everywhere, not the machine's locale.** A document,
  a config, an autosave, an .obj, an .stl, a .usda or a journal was read and
  written in whatever encoding the operating system defaulted to, which is
  UTF-8 on Linux and macOS but can be cp1252 on a Windows box in a non-English
  locale. A layer name or a file path outside ASCII round-tripped to mojibake,
  or raised, on that one machine and nowhere we could reproduce. Every text
  file now states UTF-8.

## 0.7.0 — 2026-08-18

### Changed

- **`curve` draws by control points now, and `interpcrv` is its own
  command.** These are Rhino's names, and they finally mean what Rhino
  means by them: `curve` (alias `cv`, for control vertex) pulls a NURBS
  curve toward the points you pick, and `interpcrv` runs one through them.
  Serpentine's `curve` used to be the interpolating one, so a Rhino user
  typing the command they use most got the other tool with no sign that
  anything was wrong: both make a smooth curve through roughly the right
  place, and only the control points give it away. A script, alias or habit
  that relied on `curve` interpolating should say `interpcrv`.

### Added

- **You can see the curve while you are drawing it.** Both curve commands
  now ghost the curve the next click would make, instead of showing only
  the points already picked and the straight chain between them. That chain
  is the one shape the curve is not: an interpolated curve bulges away from
  it, and a control point curve does not go through the middle of it at
  all. So `interpcrv` drops the chain entirely, while `curve` keeps it,
  because there the chain is the control polygon and part of what you are
  drawing rather than a stand-in for it.

- **`dir` and `flip`**, Rhino's pair for direction. Which way a curve runs
  and which way a surface faces are invisible until something draws them,
  and then they decide what happens next: which end an offset comes out on,
  which way a sweep travels, which side a shell thickens. `dir` stands green
  arrows on what you picked, along a curve or off a surface, and stays up
  with Flip on the prompt so you can turn a face round and watch the arrows
  come back the other way. `flip` is the same edit without the looking.
  Reversing works on the geometry rather than the topology, so a circle
  turned round is still a circle rather than the b-spline a conversion would
  leave behind. The arrows are a fixed size on screen and they belong to the
  command: they go when it ends, including on Escape.

- **`undoview` and `redoview`**, a history for the camera. An orbit that
  went too far leaves the drawing exactly as it was, so the general undo is
  no help at all: there is nothing about the model to take back, and what
  you want is the view you had a second ago. A whole gesture is one step, so
  a drag that turns the model right round comes back in one, and so does a
  burst of wheel clicks. Typing `top` or running `zoomextents` is a step
  like any other. Each pane keeps its own history, because where the Top
  view has been says nothing about where Perspective has been.

- **`lockother`**, the other half of isolate. Isolate takes the rest of the
  drawing off the screen; this leaves it up to line the new work against and
  only stops you picking it, which is what you actually wanted when the
  thing you keep catching is a background curve you have no intention of
  moving. What you picked stays picked, and `unlockall` releases the rest.
  The scripting API reports `locked` on every object now, so a script can
  see why a pick found nothing.

- **`insertknot`, `insertcontrolpoint`, `removeknot` and
  `removecontrolpoint`**, under Rhino's names. Inserting a knot is the one
  edit that hands you a control point without moving the curve by so much
  as a tolerance, so you can get a handle where you want to pull from
  rather than making do with the ones the curve was built with; Automatic
  puts one in the middle of every span. Removing a knot goes the other way
  and does move the curve, so the command says by how far. With several
  curves picked, the point you click says which one you meant and which
  knot you meant. Both commands turn the control points on for what you
  picked, and both preview under the cursor: the control polygon you would
  get for an insertion, the curve you would be left with for a removal.

### Fixed

- **A closed control point curve is now closed all the way round.**
  `make_control_curve(..., closed=True)` took the argument and ignored it,
  and built an open curve. It builds a periodic one, so the poles are a
  ring with no first or last and the curve runs through the seam as
  smoothly as it runs anywhere else, rather than meeting itself at a
  corner.

## 0.6.3 — 2026-08-13

### Added

- **Alt and a swipe turn the view to the nearest axis.** Blender's gesture:
  hold Alt, flick the orbit button the way you want to go, and the view
  makes a quarter turn and settles on whichever axis it lands nearest. It is
  for a single maximised pane, where the alternative is a function key or
  the View menu. The turn is about the camera's own up and right rather than
  world Z, so a sideways swipe still goes somewhere from Top, where the
  world axis is the one you are looking down. A perspective pane comes out
  perspective, seen from the top, and an ordinary drag orbits straight back
  out of it; a pane that was already parallel lands on the whole named view,
  construction plane and label with it. A flick too short to mean anything
  is handed back to the button, so Alt and a click still opens the popup.

- **Views turn rather than cut.** The swipe, F1 to F4, the View menu and a
  pane's title menu all take about a fifth of a second to get there, easing
  out of the motion. Front and Back are the same picture on a symmetric
  model, so a cut says nothing about where you went and the eye has to
  work it out again; a turn shows you. The camera takes the shortest way
  round, which is the way your hand went, since a swipe turns at most 135
  degrees. A perspective pane asked for a named view stops foreshortening
  as it sets off, while it is moving quickest, rather than popping once it
  has settled. Anything you do next lands the turn at once, so two quick
  presses are two turns and never a race, and `set_viewport` over RPC still
  arrives immediately, as scripts that read the camera back expect.
  `display.view_transition_ms` sets the length; 0 cuts as before.

### Fixed

- **Pressing a space tab draws that space.** Switching between the model
  and a layout told the pane which space it was in, asked for a frame, and
  then rearranged the docks underneath it, which threw the frame away. The
  tab, the title and the echo all changed and the pane went on showing the
  space you had just left until a scroll or an orbit asked for a frame by
  accident. It only bit when both tabs held the same arrangement, which is
  why a brand new layout always looked right: going from four panes to one
  moves every pane, and a pane that moves is redrawn anyway. The frame is
  now asked for once the docks have stopped moving.

- **A viewport that cannot draw says so instead of breaking something
  else.** An error in a frame was an error let out of a Qt virtual call,
  and Qt carried on: the next thing Python was asked for, usually the size
  of some unrelated widget, was what reported it, as a SystemError naming a
  widget that had nothing to do with it. The frame now keeps its own
  errors, prints the traceback that used to be thrown away, and stops
  drawing that pane rather than repeating itself once per repaint.
  Redocking the pane, or reopening the window, builds a new context and it
  tries again.

## 0.6.2 — 2026-08-12

### Added

- **Right-clicking a layout tab renames, duplicates or deletes that sheet.**
  The only way to work on a sheet was knowing the `layout` command had
  those words inside it. The menu acts on the tab you clicked, so it is
  never the wrong sheet, and it asks first when there is work on the one
  you are deleting. Duplicate gives every item on the copied sheet a fresh
  id rather than only the details, and counts the name up instead of
  handing out 'Site plan copy' twice, which is what the command line tells
  sheets apart by.
- **Delete takes control points, one piece of structure at a time.**
  Delete with control points held takes those points rather than the whole
  object. A curve that runs short of points degrades instead of refusing: a
  closed curve opens once two points are left, two points collapse to a
  point object, and deleting the last one takes the object with it. Joined
  wires of mixed degree still refuse a shared corner, which is the one case
  with no honest answer. The command says what changed, because the
  viewport cannot once the points are gone.
- **A click back on the first point closes the curve.** Drawing a loop
  meant reaching for the Close option, when the gesture people already make
  is one last click on the point they started from. End osnap puts that
  click exactly on the stored point, so the tolerance only has to absorb
  float noise rather than aim. Two points down is not yet a close: a
  zero-area loop is never what the click meant.
- **Double-clicking a .serp file opens it.** Each platform allows a
  different amount of help, so `setdefaultapp` asks for what it can get.
  Linux registers the MIME type and desktop entry and sets the default
  outright, Windows opens the Default Apps page because the UserChoice key
  is hash-protected against applications setting it themselves, and macOS
  declares the document type in the bundle and points at Finder's Change
  All.

### Changed

- **Escape puts the control points away.** Escape gave up whatever was in
  hand, a running command or the selection, but had nothing to say about
  control points: a drawing covered in markers stayed covered until you
  remembered F11. It gives up one thing at a time now, most recent first:
  the command, then the points, then the selection. The object stays
  selected while the points go, so the key you already press to back out of
  things backs out of point editing too.

### Fixed

- **Deleting a sheet leaves the view somewhere sensible.** Deleting hands
  you the tab below rather than sending you home to Model, which was only
  ever the right answer for the first sheet. It also moves any pane still
  pointing at that sheet: a pane nobody asks to redraw keeps the last frame
  it drew, so a deleted sheet stayed on screen until something else caused
  a repaint. The rule lives in the tab refresh, so the menu, the `layout`
  command and undo all follow the same one.
- **A selection request says why it ignored what you had selected.**
  Running `booleanunion` with 17 meshes selected parked the command at
  "Select 2 solids" with no word about the selection it had thrown out, and
  every click from then on read as a dead viewport. The kinds filter speaks
  for itself now, in the words the filter actually used, and 'all' of
  nothing explains itself instead of falling into the Enter-on-nothing
  cancel. A partly usable selection is carried into the pending pick, so
  adding to it completes the answer rather than starting the count from
  nothing. A control point clicked mid-request is carried through as well.
- **Hiding control points lets go of them.** A held control point is what
  `move` moves and what the gumball stands on, and after F11 those were
  markers nobody could see: the next `move` would quietly drag invisible
  corners instead of asking which objects to work on.

## 0.6.1 — 2026-08-09

### Added

- **A story can show the app that made it.** `turntableui` records the
  current shot turning inside the whole Serpentine3D window, ready for an
  Instagram story: 1080x1920, 30 fps and fifteen seconds by default. It
  keeps the camera's target, distance and elevation, fits the UI without
  cropping or stretching, leaves quiet dark space for a caption or link
  sticker, and puts the live camera exactly back where it started.

### Fixed

- **A turntable holds one camera distance all the way round.** Every frame
  used to fit the model independently, so a rectangular object made the
  shot breathe in and out as its wide and narrow sides turned past the
  camera. The farthest required framing distance is chosen once now and
  kept for the whole orbit, without losing any part of the model.
- **UI turntables fill Retina and HiDPI story frames.** Qt carried the
  monitor's device-pixel ratio into the window grab, then treated the
  already-scaled pixels as logical ones and drew the app at half size in
  a field of empty black. The ratio is normalised before compositing, so
  the window fills the intended width on high-density displays too.
- **One imported mesh used to stop every command in the session.** A
  triangle mesh cannot be written as a BREP, and the journal's idle flush
  tried anyway. The flush is the first thing a command does, so after an
  FBX or OBJ import, delete, hide and move all quietly did nothing, on
  the whole drawing and not just the mesh. Meshes now serialise properly,
  so they record, replay and land back in the right place. Saving a
  drawing with a mesh in it works again too.
- **A journal that fails no longer takes your work with it.** The
  recorder gives up, says so on stderr, and leaves the app alone.
  Whatever it wrote up to that point still replays, and
  `serp3d replay --check` names the moment it stopped rather than letting
  a short recipe look like a complete one.
- **STEP export explains itself.** A mesh handed to the STEP writer used
  to surface a wall of OCP argument signatures in an "Export failed" box.
  Now the solids and surfaces go out and the echo says how many meshes
  stayed behind. A drawing of nothing but meshes gets a plain sentence
  pointing at OBJ, STL or 3MF.
- **Journals are no longer deleted to make room.** The journal directory
  used to keep only the newest forty sessions and drop the rest at every
  launch, which is how a cache behaves and not how a recipe does. A run
  of short sessions could quietly evict a week of real modelling. Now a
  session that recorded any work is kept forever, at any age and any
  count. A session that recorded nothing removes its own file when you
  close the window, and one abandoned by a crash gets swept a day later,
  so opening the app to look at it still leaves nothing behind.

## 0.6.0 — 2026-08-09

### Added

- **Every session is a recipe now.** Serpentine3D keeps a journal as you
  work: each command and every point, number and selection it actually
  received, resolved through snaps and planes, written to
  `~/.local/share/serpentine3d/journals/` as it happens. Gumball drags
  and control point edits ride along as exact geometry, one entry per
  undo step. `serp3d replay <journal> --check` cooks the whole session
  again headless and proves the result identical, which also makes a
  journal the best bug report there is: a file that reproduces your
  session keystroke for keystroke on someone else's machine. Undo, redo,
  cancelled commands, files opened mid-session and drawing inside details
  all replay as they happened. `SERP3D_NO_JOURNAL=1` turns it off.
- **A session replays as a timelapse.** `serp3d replay <journal> --video
  build.mp4` re-executes the session under a slow orbiting camera and
  renders it, no screen recording anywhere: your pauses compress by
  `--speed`, each command lands in a caption band as it runs, and the
  same session comes out 16:9 for a video or `--aspect 9:16` for a reel
  without remodelling a thing. A fumbled take never appears, because the
  journal only holds what was actually done.
- **The `turntable` command.** One command walks the camera around the
  model - the selection if there is one - and writes an .mp4: seconds,
  frame shape (16:9, 9:16, 1:1) and the file are all it asks. Frames
  render offscreen at 1080p whatever size the window is. ffmpeg does the
  encoding; without it you get numbered PNGs and the line that assembles
  them.
- **A quiet end card.** `--endcard` on a replay video, or the
  `media.endcard` setting for turntables, closes a clip with a dark
  card: Built with Serpentine3D, and the address. Off unless you ask.

- **Apparent intersection snaps.** Two curves that pass one over the other
  never meet, so `Int` has nothing to offer at the place they cross on
  screen, and in a Top view that place is very often the one you are
  pointing at: where a rafter runs over a wall, where a rail crosses the
  edge of a solid. The new **AppInt** button on the osnap bar gives you
  that point, on whichever of the two is nearer the camera, since that is
  the one you can see there. Edges of solids count, and so does a curve
  that passes over itself. Where the two really do touch you get `Int` as
  before rather than the same point twice under two names. This snap
  belongs to the view you are looking through instead of to the drawing,
  so it moves when you orbit and it is worked out fresh every time the
  cursor moves. It starts switched off.

- **More than one way to say a shape.** An arc is start, a point on it,
  end. Unless what you know is the center and the sweep, in which case
  those three picks are a puzzle about a shape you could already describe.
  The creation commands now take options the way Rhino's do: words in the
  prompt's parentheses that you type (a prefix is enough) or click, as
  chips beside the command line. `arc` gains *Center*, where a typed
  number is the sweep in degrees and a minus sign turns it the other way,
  and *StartEnd*, which pins both ends first and bends the middle after.
  `circle` gains *2Point* across a diameter, *3Point* through anywhere,
  and *Diameter*, which makes a typed number mean the width across.
  `rectangle` gains *Center*, spread evenly with clicks or typed sides,
  and *3Point*, which lays one whole edge first so the rectangle can lean.
  `ellipse` gains *Diameter*, taking the first axis end to end at any
  angle. `line` gains *BothSides*, growing evenly out of its middle. `box`
  gains *Center* for its base, `sphere` gains *2Point*, and a `curve` can
  now *Close* back on itself smoothly, as a polyline always could. The
  polyline's own close, and every word like it, is now a clickable chip
  too.

- **`extractsrf`.** Ctrl+Shift-click faces of a polysurface, run it,
  and they come away as surfaces of their own while what is left sews
  back into one open polysurface with a hole where they were. `Copy`
  defaults to No, the way Rhino has it, because the usual reason to
  pull a face off is to rebuild it, and a duplicate sitting exactly
  where the new surface has to go is in the way. Say Yes and the
  original stays whole. Take every face of an object and the object
  goes too rather than staying behind as an empty shell. What you
  extracted is what you are holding afterwards, so the gumball is
  already on it, ready to slide it clear.

### Fixed

- **Sub-object picking goes by depth.** Ctrl+Shift+click and the click
  went to whichever edge fell nearest the cursor on screen, with faces
  looked at only once no edge was within reach at all. On a box that
  means the three edges meeting at the hidden far corner take every click
  aimed at the face in front of them, and there is nowhere else to click
  for that face, because the corner sits in the middle of the shape.
  Edges and faces are now ranked against each other on how far in front
  of the camera they are, the edge counted a thousandth nearer so that
  the face it borders cannot take its click. A wireframe view draws no
  faces, so there is nothing there to take a click or to hide an edge
  behind.

- **Control points round the back stop taking clicks meant for the
  front.** They were ranked on how close they landed to the cursor and on
  nothing else, so on any shape with a far side the point behind won
  whenever it happened to fall a pixel nearer, which on a surface seen
  face on is most of them. Points within a few pixels of each other now
  all count as under the cursor and the front-most of those wins, the
  same rule the edges already followed.

- **`osnap mid toggle` and its relatives now change the snap you are
  using.** They wrote the setting to the config file and stopped there, so
  the osnap bar redrew itself from a snap index that had never heard about
  it and the button flipped back. The setting only took hold next launch.

- **Ortho from a snapped start point stays level.** Hold Shift in the
  Front view, begin a line on a corner that sits behind or in front of
  the construction plane, and drag sideways: the line looked level in
  that view and came out diagonal in Top and Perspective. The
  constrained end kept the plane's depth instead of the start point's,
  so any ortho line begun on existing geometry slid back onto the
  plane. Ortho now means the point lies on an axis through the one you
  started from, all three of its coordinates.

- **Tab holds the direction you aimed with Shift.** Square a line off
  with Shift, press Tab to freeze that direction, then let go of Shift
  and the direction went with it: nothing had been frozen, and the next
  click drew wherever the cursor was. As far as the keyboard is
  concerned Shift+Tab is a key of its own rather than Tab carrying a
  modifier, and only the plain Tab was being listened for. Since Shift
  is what holds ortho, the Tab that worked was the one nobody presses.

- **A flat face is no longer drawn as though it were curved.** A wall
  swept from a NURBS profile, and every extrusion read out of a .3dm,
  arrives with its faces stored as freeform surfaces rather than as
  planes. Isocurves were decided from that stored name, so those walls
  came back under a grid of lines describing nothing: on a flat face
  an isocurve is a straight line lying in the plane of the edges
  already drawn around it. Flatness is measured now instead of taken
  on trust, which also draws those objects quicker, because working
  the lines out cost far more than deciding to skip them.

## 0.5.11 — 2026-08-06

### Added

- **A pane can show a sheet while the panes next to it show the model.**
  The tabs along the bottom are workspaces now, but a space is still a
  property of a pane underneath them, so a pane's own title menu lists
  Model and every sheet in the drawing. Point one pane at Layout 1 and
  leave the other three on the model, and the Model tab keeps that
  arrangement for you. Rhino makes you leave model space to look at a
  sheet.

- **The gumball is on the sheet now.** A detail, a note or a dimension moved
  by dragging the thing itself, which wanted a steady hand and gave you no way
  to say how far. Whatever is picked on a sheet now gets handles of its own: an
  X arrow, a Y arrow and the pad that takes both at once, standing in the same
  place and drawn at the same size as the gumball you already know. Drag one
  and the readout gives the distance in millimetres, or type the distance if
  you want an exact one, and ++esc++ puts it back. Nothing turns and nothing
  scales, because nothing a sheet holds has an angle or a size a handle could
  honestly change. A locked detail offers no handle at all and stays where it
  is when the rest of the selection moves. Step into a detail and the model's
  gumball takes over, since what is picked in there is a model object.

- **The gumball extrudes.** It is already standing on the line you want a
  surface off, with an arrow pointing the way, so the only thing between you
  and the surface was having to leave it, type `extrude` and pick the line
  again. Drag the filled box on any axis and a curve grows a surface along
  that axis and stays where it is, a closed curve gives you the solid it
  encloses rather than the four walls of it, and a surface becomes the solid
  it sweeps out. A selected edge grows a surface of its own and leaves the
  object it came off alone. Type a distance instead of dragging if you want
  an exact one, and drag back to nothing if you change your mind, which
  leaves the drawing as it was. ++ctrl++ and a translate arrow does the same
  thing, for the hand that arrived from Rhino knowing it.

- **The two boxes on each gumball axis now say what they do.** Scale has
  moved to the far side of the pivot, drawn hollow on a dashed leader that
  mirrors the arrow, which leaves the filled box on the shaft to be the
  extrude handle, the way Rhino has it. Each axis now reads as one handle
  with an end of its own either way, the two boxes are told apart by their
  look and by which end they sit on rather than by something you have to be
  holding down, and the filled box appears only where there is something to
  grow: a solid does not offer one, and neither does a gumball standing on
  control points.

- **A rubber band round some vertices now takes the vertices.** Points on gave
  you one way to pick a control point, which was to click it one at a time.
  Dragging a rectangle round a row of them selected the curve they belong to
  instead, because the band only ever asked which objects it had caught and
  knew nothing about the points. It asks for points first now: a window or a
  crossing band takes every control point inside it, ++shift++ adds to what
  you are already holding and ++ctrl++ takes some back out, exactly as
  clicking them does. When the band catches no points it goes on to pick
  objects the way it always has.

- **Move, rotate, scale and mirror work on the control points you are
  holding.** They only ever asked which objects to work on, so a corner you
  had picked was either ignored or moved along with the whole curve. When
  some control points are held they are what the command is for, and it goes
  straight to asking where to move them from: `move`, `rotate`, `scale`,
  `scalenu`, `scale1d`, `scale2d`, `rotate3d` and `mirror` all put the held
  points through the same transform they would have put the objects through,
  live preview included. The points are still held when the command ends, so
  the next nudge does not start with picking them again. Surfaces as well as
  curves.

### Changed

- **The `+` beside the Model tab says what it makes.** A drafting sheet is
  the one thing in the app you would never guess was behind a bare plus, so
  it reads `+  New layout` until you have made one and goes back to a `+`
  once you have. Its menu and tooltip call them layouts too, which is what
  the tabs have always called them.

- **Ctrl and the orbit button is now what orbits an ortho view.** Shift used
  to do it, and Shift is held for so much else while you draw that Top kept
  swinging round into an axonometric view when nobody asked. Shift now pans
  wherever you are, ++ctrl++ orbits wherever you are, and a plain drag still
  orbits in perspective and pans in Top, Front and Right.

### Fixed

- **A layout is a workspace of its own.** Pressing `+ New layout` turned
  whichever pane you happened to be in into paper and left the other three
  showing the model beside it, which is not a drafting sheet. Press it
  again and a second pane went the same way. And when the pane you were in
  was tabbed away behind another one, the button appeared to do nothing at
  all, which is how it was reported. A space was a setting on a single
  pane, while the strip along the bottom looked like it spoke for the
  window, and the two never agreed. Each tab is an arrangement of panes
  now. Model holds the ones you model in, a sheet opens as the sheet
  filling the area, and every tab hands back the arrangement you left it
  in, splitters and all. Properties, Layers and Display sit still through
  all of it.

- **The `+` button asks which paper size.** Clicking the wide part of it
  made an A3 and only the small arrow beside it offered a choice, so the
  size you got depended on which half of a thirty pixel button you hit.
  The whole button opens the menu now.

- **The gap between the Model tab and the button next to it.** A tab bar
  reserves room for the scroll buttons it might one day need and asks for
  that room as a minimum, so a strip holding the one `Model` tab still
  demanded fifty pixels more than the tab, and there they sat. It only
  needs that floor when the tabs are wider than the strip, which with one
  tab they are not. Enough sheets to fill the strip and the scroll buttons
  still turn up.

- **Text picked out of the command history can now be copied.** You could
  always drag a selection across the echoed history and it lit up like a
  selection, but nothing would take it. Typing goes to the command line
  wherever you clicked, which is what it should do, so the history never
  holds the keyboard focus and never saw ++ctrl+c++: the key reached the
  Edit menu's Copy instead, which copies geometry, and with no object
  picked it quietly did nothing. Copy asks the history first and the
  drawing second now, so an error message you can see is an error message
  you can paste into a bug report. Go back to a pane and the selection is
  dropped, so the next ++ctrl+c++ over a picked object still copies the
  object.

- **The command area can be dragged taller.** It was pinned shut two ways
  over: its contents were laid out with a fixed height, which handed the
  dock a maximum equal to the height it opened at, so there was no separator
  to take hold of, and the history view inside it was capped at four lines,
  so even had the dock grown the history would have sat in the same four
  lines with the new room empty below it. Both caps are gone. Take the room
  off the viewports whenever you want to read further back, and it is the
  history that gets it rather than a gap under the prompt. It still opens at
  the height it always did.

- **`4view` lays the four panes out again, whatever state they were left
  in.** It built the 2x2 the first time it was asked and after that only
  un-hid the three side panes, which made every way of disturbing the layout
  a one-way door: close the Perspective pane with the x on its title bar and
  nothing brought it back, drag two panes onto each other into a tab stack
  and they stayed stacked, float one off and it stayed floating. The
  arrangement is saved between sessions too, so a window that got into that
  state came back into it on every launch. Asking for four viewports now
  means four viewports, in a 2x2, every time, and `1view` gives you back the
  one pane whether or not it is the one you closed.

- **Solid primitives are built on the plane you draw them on.** `box`,
  `cylinder`, `cone`, `torus` and `helix` all read their base off the world X
  and Y axes and stood up the world Z axis, whichever pane you were working
  in. A box started in the Front pane got nowhere at all: its two base
  corners differ in X and Z there, the command saw no Y between them, and all
  you got was a rubber line and a complaint about a zero width. They ask the
  construction plane now, so a cylinder drawn in Front comes at you and a box
  drawn in Right stands up out of that pane. `arraypolar` turns its ring
  around the same plane instead of always around world Z.

- **The gumball only offers to grow a thing where growing it makes
  something.** The filled box turned up on all three axes at once, so a flat
  surface offered to be swept sideways within its own plane and a straight
  line offered to be swept along its own length, both of which hand back what
  you started with. Pull a surface off a line now and the surface is left
  with one box, on the axis it faces. The other two axes keep their arrow, so
  a Ctrl-drag along one of them moves the thing rather than laying a
  flattened copy on top of it.

- **A curve cutter now cuts the way the pane it was drawn in is facing.**
  `booleansplit`, `split` and `trim` all sweep an open curve into a cutting
  surface, and the sweep went straight up the world Z axis whichever pane you
  were looking at. So a line drawn across a box in Front, which looked like a
  cut through the middle, came back as a cut down the end. The sweep now
  follows the normal of the plane the command is drawing on: front to back in
  Front, side to side in Right, and still upward in Top and Perspective,
  where it was already right.

- **Right-click no longer repeats undo or redo.** They join delete on the
  list of commands a reflex is not allowed to run again: both already have a
  key and a button of their own, so a right-click meant for something else
  should not walk the drawing back a step. They no longer become the repeat
  target either, so after undoing a circle you got wrong, right-click hands
  you another circle to get right.

- **Points on now shows in every pane.** It was kept per viewport, so turning
  a curve's points on in the Top view left the Right view drawing a bare
  line: no markers there to pick, and a corner picked in one pane showed as
  picked in no other, gumball included, because a gumball will not stand on a
  point its own pane is not showing. Points on belongs to the drawing, so all
  four panes agree about it.

- **Points on now looks like points on.** The markers were two arms along the
  world X and Y axes, which is a cross only when you happen to be looking
  down Z: from anywhere near the horizon both arms lie edge-on and the marker
  flattens into the curve it is sitting on. They were also drawn white, on
  curves that are usually white. Each point is a small square facing the
  screen now, the same size on the glass wherever it sits, in a cool blue
  that nothing else in the viewport uses, with a dark border round it so it
  reads on a pale object as well as against the background. Held points stay
  gold and are drawn larger, since the gumball stands on top of them. The
  control polygon joining the points is quieter than it was, so the points
  read louder than the lines between them.

- A boolean now leaves what it made selected, so the gumball is on it. Every
  command let go of the selection when it was done, which is right for most of
  them: you picked those objects to say which ones, and the pick has been
  spent. A boolean is the other sort. It eats what you picked and puts
  something else in its place, so letting go left you holding nothing at all,
  and the gumball that had been sitting on the solid you were working on
  simply went away rather than moving to the pieces that replaced it. Split
  hands you its pieces, union and intersection the result, and difference the
  objects it cut into.

## 0.5.10 — 2026-08-05

### Added

- **A control point you have clicked is a picked thing.** Points on for a
  curve used to draw them and let you fling one about with the mouse, and
  that was all: clicking a point selected nothing, so the gumball had
  nothing to anchor to and stayed on the whole curve. Now it comes to the
  point, ++shift++ adds a second, and the arrows, ring and knobs move the
  points they are holding and leave the rest of the curve alone. A held
  point is drawn gold. A point is asked for before a gumball handle,
  because both can be under the cursor at once and the point is the more
  particular thing to be pointing at.

- **`selpt` selects every point object**, the way `selcrv`, `selsrf` and
  `selsolid` already do for the rest.

- **A viewport can fill the window.** ++ctrl+m++, a double-click on a
  viewport's title, or `max`. `1view` looked like this and is not: it hides
  the three aux panes and leaves the *primary* one, so working in Top and
  asking for a single view lost Top. There was no way to make an aux pane
  full-size at all (GitHub #5). Maximise takes the pane you are in, and the
  second press puts back the layout you had, splitter positions included,
  rather than rebuilding the even 2x2.

- **Surface isocurves and edges can be switched off.** There is a Display
  panel beside Properties and Layers, and `isocurves` and `surfaceedges`
  commands. Rendered used to draw the wire cage over every surface just as
  shaded does, and on a surveyed model that is what you see instead of the
  model (GitHub #5). Each display mode now has its own default, rendered's
  being off, and the panel sets a per-viewport override on top that
  survives a mode change. It is the pane's own setting, so four panes stay
  four panes.

### Changed

- **Hidden geometry is read but not converted.** An object the file
  marks hidden now arrives as a promise of geometry rather than the
  geometry itself, and is converted when you tick its layer back on,
  unhide it, export, or otherwise ask for it. On a 61 MB survey drawing
  with three layers ticked, opening goes from 10.73s to 8.79s on four
  cores and 6.63s to 5.71s on eight (GitHub #5).

  One consequence worth knowing about: objects the file did not name take
  their `3dm object NN` numbers from the object order now rather than the
  order shapes came out of the converter, so those numbers differ from
  what an older build gave the same file. Objects the file does name are
  untouched.

### Fixed

- A typed length is now a point at every point prompt. It only became one
  where the command named an axis of its own, or where ++tab++ had frozen a
  direction. At the end of a line, the next vertex of a polyline, the far
  corner of a box, the number came back as coordinates and the prompt sat
  there, so a shape begun with the mouse could not be finished from the
  keyboard. The direction is read off the point the cursor is making, so
  object snap, grid and ortho all have their say before the number is
  applied, and ++tab++ still wins where it is held.
- A number at the far corner of a box or a rectangle is a side, not the
  diagonal, and which quadrant the sides run into is read off where the
  cursor is aiming.
- With four panes up, a typed length is aimed by the pane the mouse is in
  rather than the pane the command happens to be acting on.
- Scale1D would not take a factor. Every other scale offers one the moment
  it has a base point; Scale1D wanted a reference point, so clicking the
  base and typing 0.5 scaled nothing.
- Clicking a pane never made it the active one. The window had two
  `eventFilter` methods and Python kept the second, so every pane but
  Perspective was live to draw in and dead to everything that asks which
  pane you are in.
- Dragging a box round a point object selected nothing: the box pick looked
  for edges to cross and triangle vertices to fall inside, and a point is
  neither.
- Points on did nothing for a polyline. Every route to a control point went
  through one edge's b-spline and gave up the moment it was handed more than
  one, so the commonest thing anybody draws was told to explode itself
  first. A corner is two poles underneath but one point to the hand, so
  dragging it moves both its segments together.
- The rubber band, the frame readout and the ghost of a typed number went to
  the Perspective pane wherever you were drawing. They belong in every pane;
  the distance itself is written beside the cursor, in the one pane it is in.
- A line begun in one pane could not be finished in another, and Front and
  Right could not produce a point at all. Every pane drew on the world XY
  plane, and a pane looking along that plane sends its pick ray straight
  down it, never meeting it. A pane set to a named standard view now draws
  on the plane that view faces, so half a four-pane layout is somewhere you
  can draw as well as look, and those panes get a grid of their own instead
  of the world grid seen edge-on.
- The toolbar and the panes came up torn on some launches. The toolbar and
  menu bar were built after the saved layout was restored, so last session's
  dock sizes were laid into a window one toolbar narrower than the one
  anybody sees, and the two passes that settle the layout afterwards never
  asked the panes to draw again at the size they had just been given.
- Every object in a file got a display mesh and vertex buffers whether or
  not its layer was switched on, because the viewport drew
  `visible_objects()` but reconciled its GPU cache over `all()`. The
  510 MB file in GitHub #5 has roughly 65,000 objects and three ticked
  layers, so about 93% of that work was for geometry no draw loop would
  reach. Buffers are released when a layer goes off now, and rebuilt when
  it comes back on.

## 0.5.9 — 2026-08-03

### Added

- **++ctrl++-click stands a vertical up from the construction plane** —
  Rhino's elevator mode. Click a point on the CPlane with ++ctrl++ held and
  the pick runs up the axis through it, so the height can come from the
  mouse or be typed at the prompt. It is the same lock Tab takes, which is
  why everything the lock already does comes with it: the readout, the typed
  distance, the release at the next point. A command that picks along an
  axis of its own, like the height of an extrusion, keeps it.

### Fixed

- Object snaps stopped working while a direction was held. Locking one took
  the point over completely and never consulted them, which left no way to
  run a line out to the height of something already drawn. A snap can't pull
  the point off the locked line, but it now says where along it the thing it
  found sits.
- A locked direction takes a typed length. Tab freezes the direction the
  cursor is pointing in, and the prompt has said "type a length" since it
  landed, but nothing carried the lock as far as the parser: only a command
  with an axis of its own, like the height of an extrusion, accepted a bare
  number. `line` after Tab still wanted a mouse move and a click, or polar
  coordinates typed out in full. A command that names its own direction
  still keeps it, and typed coordinates still override both.

## 0.5.8 — 2026-08-02

### Fixed

- A Make2D curve no longer takes the program with it. `make2d` builds its
  curves on the projection plane, so they carry a 2D curve and the plane it
  lies on rather than a 3D curve of their own, and OCCT answers a request for
  the 3D one with nothing at all. Both places that asked took the answer at
  face value: writing a drawing out to `.3dm` to send to a Rhino seat, and
  reading a curve's control points, which is a button on the tool strip and so
  needs no export to reach. Neither raised — the process died where it stood,
  with whatever was unsaved. Nothing else was affected: lines, arcs, circles,
  interpolated curves and a solid's own edges all carry real 3D curves and all
  wrote correctly. The missing curve is now computed from the 2D one and the
  plane before either operation runs.

- The title block and the scale bar are readable on the sheet. Both drew their
  own text through their own linework. The project name and the drawing title
  were positioned from the top of the whole block instead of from the rule
  under each row, so the project name sat across the frame and the title had
  the rule below it struck through the middle. The scale bar stands above its
  baseline and its labels were drawn on that same baseline, which put the
  leading digit of "1000 mm" inside the last black segment and hid the "0" at
  the left end under the first; the labels go below the bar now.

- The tool palette can be measured before it has been laid out. Its size hint
  read a height that is only worked out once every button exists, and a hint
  asked for any earlier raised inside a Qt override — where it surfaces not as
  itself but as a bare `SystemError` naming whichever widget Qt happened to be
  laying out at the time.

## 0.5.7 — 2026-08-01

### Added

- `.3dm` files for Rhino 5 through 8, written from Save as well as Export.
  Everything went out as Rhino 8, so a file sent to a colleague on an older
  seat would not open at all, and `.3dm` was reachable only through Export —
  `save out.3dm` wrote `out.3dm.serp`. The export dialog now lists Rhino 8,
  7, 6 and 5 as separate filters and writes whichever was chosen; Save and
  Save As offer the same four beside the native format, noting that layouts
  and history live only in `.serp`, and the save command keeps any writable
  extension you type. The docs called `.3dm` an exact round trip, which it is
  not: curves stay NURBS, surfaces write as meshes, and STEP is the exact one.

- The window comes back the way you left it. Geometry, dock sizes and the
  viewport layout all reset on every launch, and the side panel was re-imposed
  at 280 px however wide you had dragged it — which reads as a program with no
  standard arrangement to set. All three are saved on close and restored next
  launch. Only a window somebody actually saw writes them, so a headless run
  closing cannot overwrite a real layout with a default-constructed one. The
  drag separator goes to 6 px with a gold hover so it can be found, and
  Settings → Display gains the display mode new viewports open in, instead of
  always shaded.

### Changed

- A new drawing opens in four viewports, and each pane's title bar is its own
  menu. Both the quad layout and the per-viewport display menu had shipped
  already; this is about where they are rather than what they do. Four
  Viewports and Single Viewport move out of View → Viewports up into View
  itself, leaving behind the rarer business of adding panes. A pane's title
  now carries the view, all eight display modes, zoom extents and the layout,
  acting on that pane rather than on whichever one was last clicked, and it
  says what the pane is showing. The translucent chips that floated inside
  each viewport did half the same job a thumb's width away, so they are gone —
  the title menu has everything they had, Back, Left and Bottom included. The
  four-viewport start is a default only: the layout you leave in is still the
  one you come back to.

### Performance

- Opening a large mechanical `.3dm`: 194.6 s to 51.3 s on a 230 MB cab file.
  Such a file is one or two enormous unioned polysurfaces, and only meshes
  were ever split across the worker pool, so a 19105-face solid was a single
  worker's problem for two and a half minutes while the rest of the pool sat
  idle — every core busy, one of them doing the work. Breps past 512 faces
  (`SERP3D_IMPORT_SPLIT_FACES`) now go out as face ranges the way big meshes
  do, each worker caching the brep's edge table once, and the pieces are sewn
  back into a solid when the last one lands. The per-face edge prune, paid
  19105 times, was also sweeping all 48k edge boxes; it binary-searches boxes
  sorted by least x instead, so only the candidates in the face's span are
  compared. Same 1601 objects out.

- Four viewports cost one copy of the model rather than four. Every viewport
  uploaded its own vertex data for every object: on the cave file 2485 MB of
  GPU buffers where 621 MB would do, and about 2 GB of resident memory for
  the three extra views. Buffers are shareable between contexts in a share
  group, so they are uploaded once and handed out through a reference-counted
  registry; vertex arrays are not shareable and stay per viewport, which costs
  nothing worth counting. Switching to quad on that file went from +2029 MB of
  resident memory to +39 MB.

- Translucent objects are sorted once a frame, not once per object. A single
  object with opacity below 1 puts the whole scene through a back-to-front
  sort, and the sort key was two arrays and a norm worked out per object per
  frame — 6583 times a frame on the cave file, in every viewport, about a
  fifth of a full redraw. The distance is one vectorised subtraction now, over
  centres cached against the mesh they were read from, so an orbit reuses them
  while a remesh cannot. Five frames profiled on that file: quad 7.52M calls
  in 3.24 s to 6.07M in 2.63 s, single 0.91M in 0.63 s to 0.55M in 0.27 s. The
  drawing order is unchanged, ties and objects without bounds included.

- The GPU cache is reconciled when the scene moves rather than on every paint.
  Deciding what needs buffers, what changed linetype and what has gone was
  7064 objects of bookkeeping a frame on the cave file, four times over in the
  quad layout, to reach the same answer as the frame before. It now runs only
  when something it reads has changed — the scene revision, plus a layer's
  linetype and a finished background tessellation, neither of which notifies
  the scene. A full redraw in quad walks the scene 0 times in 40 reconciles.

### Fixed

- Zooming into a detail no longer erases the model around it. The near and far
  clip planes came from the camera distance alone, so closing in on a small
  part collapsed the far plane to a few hundred units and clipped away
  everything behind it. The near floor of 0.01, shared with the zoom clamp,
  put a millimetre detail out of reach besides. The camera now takes the scene
  bounds and derives its planes from them: far reaches the farthest corner of
  the model, near scales with how close you are. The viewport feeds it those
  bounds — the grid included, since it is drawn with the same projection —
  when the scene or the grid changes rather than per frame.

- Hidden layers and objects stay hidden through a `.3dm` round trip. A working
  Rhino file keeps its reference and construction layers switched off; the
  layer table was read but not its visible and locked flags, so opening one put
  everything on show at once. Layer visibility and lock now ride through into
  the scene, per-object hide state with them — a hidden block instance hides
  its members, whose own flags are read inside the definition — and all three
  are written back out.

- A right-click never repeats delete. Right-clicking an idle prompt is Enter
  and Enter repeats the last command, which is Rhino and worth keeping, but it
  put delete one reflex away at all times: pick, delete, right-click to get on
  with something, and whatever is picked now goes too. Commands carry a
  repeatable flag now, and one that is never repeated does not disturb the
  repeat target either, so Enter after a delete goes back to what you were
  drawing.

- New window width goes to the viewports, not the side panel. Maximising handed
  every new pixel to the Properties / Layers column: a 400 px wider window meant
  a 400 px wider panel and not one pixel more drawing, where the viewport is the
  whole reason for the extra screen. The column holds its width across a window
  resize now — maximise included, which lays the docks out half a millisecond
  before the window is told it has resized and so looked exactly like somebody
  dragging the splitter — and dragging the splitter still sets it. A panel
  restored from a saved layout may keep up to three tenths of the window and no
  less than the 280 px a fresh one opens at, so a width dragged out in a
  maximised window does not come back as half of a small one. On a 1444 px
  window that is 433 px rather than 924, and four viewports of 460 px rather
  than 216.

- Every tool stays on the tool strip. Thirty-two tools want 1076 px of column
  and a restored 936 px window gives the strip 854, so Trim, Split, Offset,
  Fillet, Join, Explode, Control points and Delete went into an extension
  chevron at the bottom that nobody finds — eight tools, Delete among them,
  gone from the palette because the screen was not tall enough. The strip is
  one widget now rather than thirty-two toolbar actions: one column of
  full-size tools, and the few that do not fit scroll into view instead of
  being hidden. A maximised window shows all thirty-two at once.

## 0.5.6 — 2026-07-31

### Added

- The About box says which version you are running. It is opened for one of
  two reasons — somebody wants to know what this program is, or somebody is
  filing a bug and needs to say what they are on — and it answered the first
  and not the second, because it never named its own version. It now carries
  a build table: the version, Python, Qt, the OpenCASCADE kernel and the
  host platform, each selectable, with one button that puts the lot on the
  clipboard in the shape an issue wants it pasted. Links to the docs, the
  repository and the support page sit alongside, and the licence and where
  the name comes from are still on it.

- `scalenu` can be pointed at rather than typed at. Every other scale command
  lets you grab a reference point and drag it to where it should end up;
  scalenu wanted three numbers and showed you nothing until it was over,
  which is the one scale where the numbers are hardest to work out in your
  head, because there are three of them and each is about a different
  direction. Its first prompt now takes a point as well as a factor: pick
  one and a second point sets every axis at once, each by how much further
  the point ended up than it started, with a ghost of the result following
  the cursor. An axis the reference point does not move along has no
  reference length, so nothing about it is being asked and it keeps its
  size. Typing the factors works exactly as before, and now previews as you
  type each one.

- You can draw on the sheet itself. A border, a title strip, a detail bubble, a
  north arrow — `line`, `polyline`, `curve`, `circle`, `arc`, `ellipse` and
  `rectangle` now draw on the paper when you are on a sheet with no detail
  entered, in millimetres, and leave the model alone. Inside a detail
  the same commands draw in the model, where the detail is looking, so nothing
  about drawing in a detail or in the model changes. Paper geometry is a real
  shape rather than a list of points, so it is saved with the sheet, carries its
  own colour, linetype and lineweight, is drawn over the details the way the
  annotations are, and comes back with an undo. A lineweight is millimetres on
  the printed page — 0.25 by default, 0.7 for a border that should look like
  one — so it prints at the width it says and is only floored at one pixel on
  screen, where a quarter of a millimetre is a quarter of a pixel. It goes out
  with the sheet to PDF and to DXF, where it lands on its own `PAPER` layer so a
  border can be turned off without losing the drawing it frames. Files written
  before this still open, and files with paper geometry in them open in 0.5.5 as
  sheets without it.

- Paper geometry can be picked. A click on a border, a bubble or a title strip
  selects it, Shift or Ctrl adds to the selection, a band takes several, the
  cursor drags what is picked across the sheet, typed coordinates move it, and
  Delete takes it off in one undo. It is picked by its ink, the way a curve is
  in the model, so a click inside a border means the page and not the border,
  and a crossing band inside one leaves it be. Picked geometry goes gold
  instead of getting a dashed box around it: two lines that overlap share a
  box, and the point of picking one is knowing which you have. A click lands on
  the annotations over the geometry first and on the geometry before the detail
  frames it is drawn across — the order it is all painted in, read from the top
  down.

- The properties panel shows the paper geometry picked on a sheet: its name, its
  ink, its dash pattern and its printed width, each one edit and one undo. The
  rows on offer are the ones that mean something there — no layer, because the
  sheet is its own ink and paper geometry is not on a model layer, and a
  lineweight and a linetype, which are a printed drawing's business and not a
  model object's. It is measured in millimetres of paper whatever the document's
  units are, and the type says "Curve on paper" so a curve on the sheet cannot
  be mistaken for one in the model. Colour falls back to the sheet's ink rather
  than to a layer's, so the reset beside the swatch reads "By sheet".

- `detail` shows you the view while you are still deciding where to put it. The
  frame is dragged as a gold dashed rectangle with the model live inside it, at
  the scale you asked for, and a readout at the corner gives its width, its
  height and that scale — so "will the plan fit on this sheet at 1:50" is a
  question you answer by looking rather than by placing a detail and undoing it.
  The view direction and the scale are asked first, because they are what the
  frame is a window onto and there is nothing to draw inside it until they are
  answered. The preview is wireframe while it moves and the placed detail is
  hidden-line as before: a hidden-line pass is one projection of the whole model,
  which is not something to repeat on every mouse move. There is no rubber band
  on the second corner any more — the frame shows both corners, and a diagonal
  drawn across the view being framed hides the one thing worth looking at.

- The model can be reached through a detail you have stepped into: its features
  snap, and its objects are picked. End, mid, centre, quadrant, intersection,
  perpendicular and nearest all find model geometry through the detail, so a
  line drawn between two corners of a solid on a sheet comes out on those two
  corners at the model's own coordinates rather than near them. A snap is looked
  for before the grid, as it is in the model window, and it reaches geometry that
  is not on the plane the detail's free picks land on — a corner behind that
  plane snaps, which is what makes a detail a window rather than a tracing sheet.
  The marker is drawn on the paper, squared to it, at the place in the frame
  where the model point appears.

  A click inside a detail picks the model object under it: Shift or Ctrl adds and
  toggles, a click on nothing clears, Ctrl+Shift picks an edge or a face, and a
  band swept inside the frame takes a window or a crossing of what it covers. The
  object goes gold in every detail it appears in, because one model object seen
  through two windows is still one object, and the commands that ask for objects
  — `delete`, `move`, `copy` — are answered by what was picked on the sheet. What
  a detail clips at its frame is not pickable through it, however near the paper
  says the cursor came, and faces answer to the detail's own display mode: a
  wireframe detail has edges to hit and no faces. Picking does not step you back
  out of the detail, and a click on the paper outside one still picks the sheet's
  own geometry, its frames and its corners. The readout counts what is picked in
  a detail as the model objects it is, not as the nothing the sheet had picked.

- The gumball comes with what you pick in a detail. Stepping into a detail and
  clicking a model object puts the same handles on it that the model window
  gives it, and they are dragged the same way: an arrow moves, a knob scales, a
  pad moves in a plane, a circle rotates, and a click that does not move arms
  the handle so an exact number can be typed instead. The readout follows the
  drag on the paper. The axes are the detail's own — the plane it looks at —
  rather than the model window's construction plane, so in a front view the
  arrows go across and up the page and the third one runs away from you, which
  is the way the drawing is being read.

  A detail looks squarely down one axis, and squarely down an axis a third of
  the handles have no drag in them: an arrow pointing straight at you cannot be
  pushed anywhere and a circle seen exactly edge-on has no arc to follow. Those
  are left out rather than drawn and refused — edge-on they land right on top of
  the handles that do work, and a handle you cannot use is worse than no handle.
  The rest are drawn over the drawing rather than in it, so an object that
  nearly fills its frame still has handles you can reach past the edge of it.

- A hidden-line detail shows what is picked. Such a detail is line work and
  nothing else — no faces to tint — and the line work was one heap of polylines
  with nothing in it to say which object each came from, so an object picked
  through one was gold in every other frame on the sheet and black in the frame
  you picked it in. Its outline now goes gold like anywhere else, and a detail in
  technical mode with it. The hidden-line pass already keeps its visible edges
  apart per object, to give each one its own dash pattern; carrying the object's
  name out alongside them is enough, because the ink is then chosen when the
  frame is painted. So picking something does not send the projection round
  again, which is the expensive part and the reason the result is cached. A
  picked object keeps its dashes, since going gold says that it is picked and not
  that it is solid, and gold is drawn last, so an edge shared between a picked
  object and one that is not reads as picked. What goes to PDF and to DXF is
  unchanged: a print has no selection in it.

  Not yet: the dashed lines behind an object are computed in one pass over the
  whole model and come back undivided, so they stay grey under a picked object,
  as do the faces a section cut fills in.

- `point` works on a sheet. It was refused there, and the reason was honest: a
  point object is a vertex, a vertex has no edges, and the sheet drew geometry
  by walking edges, so the point would have been stored and never seen again.
  The sheet draws vertices now — a small cross, the same size on screen however
  far the page is zoomed, since a point says where something is and has no size
  of its own. It is geometry like the rest of what is on the paper: clicking the
  cross picks it, either band takes it, it goes gold when it is picked, Delete
  removes it, and it is still there when the file is opened again. Placed inside
  a detail it is a model point, as everything drawn through a detail is.

  A point is a mark to work to rather than ink, so it is not printed — the same
  as in Rhino, and the reason nothing changed in the PDF or DXF export.

- `delete` takes what is picked on a sheet. It never asked the sheet at all, so
  a border or a detail frame picked on paper and then deleted left the command
  waiting for a model selection that no click on bare paper can make: it sat
  there until it was cancelled, and nothing was deleted. It removes them now,
  says how many, and Ctrl+Z brings them back. The Delete key always did this,
  and now the typed command agrees with the key.

  `move` had the same question the other way round: it asked only the sheet, so
  a model object picked through a detail was told that nothing was picked, when
  plainly something was. Both go through one rule now, and it is the rule that
  already decides where a drawn point lands — a detail is a window onto the
  model, so inside one a command works on the model and asks for objects by
  clicking them through the frame; on bare paper there is no model to ask about,
  so the sheet is the answer.

- `copy` follows the same rule. On a sheet it duplicates what is picked —
  geometry, detail frames, annotations — offset by paper millimetres, and keeps
  going until you press Enter, the way it always has in the model. Before, it
  was one of the commands that waited on bare paper for a selection that could
  not be made. Inside a detail it still copies model objects.

  The copy is a new thing on the page and not a second name for the old one: it
  gets its own id, its own shape and its own copy of anything the original held,
  so panning one detail does not swing the other. The originals stay picked and
  untouched, which is what lets a locked frame be copied — the lock is about the
  frame not being disturbed, and it is not — and means each repeat is measured
  from the same place rather than walking away from it. The whole command is one
  undo, however many copies it made.

- Ctrl+C and Ctrl+V work on a sheet, and carry across sheets. Copy takes what
  is picked on the paper — geometry, detail frames, annotations — and paste
  puts it onto whichever sheet is showing, which need not be the one it came
  from: that is how a title block gets from the first sheet to the rest. What
  lands arrives at the same millimetres it was copied from and arrives picked,
  so it can be moved into place at once and so you can see it arrived at all.
  One undo takes back the whole paste.

  The two halves ask different questions on purpose. Copy asks where you are,
  because a sheet has two things on it that could be meant — inside a detail it
  still copies model objects. Paste asks the clipboard, because what it holds
  is not in doubt: model objects go to the model wherever you are standing, and
  it says so when you are on a sheet at the time, since from bare paper they
  land somewhere you cannot see. Sheet items in the model window say to switch
  to a sheet rather than going quiet.

  Copy and paste now say what they did through the same channel as every other
  command, so scripts and the RPC bridge hear them too.

- Zoom drives what you are actually looking at. Every zoom drove the model
  camera, which on a sheet is the one thing you cannot see: `zoom Extents` on
  bare paper silently re-aimed it and left the page exactly where it was, and
  `zoom Window` was refused outright, because a window wants two points and
  bare paper has no model point to give. Inside a detail both moved the camera
  and left the detail alone.

  On bare paper a zoom is now about the page. `zoom Window` frames the
  millimetres you picked, `zoom Selected` frames what is picked on the sheet,
  and `zoom Extents` shows the whole page — together with anything dragged off
  the edge of it, which is the case you most need a way back from. Inside a
  detail a zoom is about the detail: the window you pick is model points, as
  every point in a detail is, and the detail is re-aimed and re-scaled to show
  it, exactly as rolling the wheel there does. A locked detail stays put, for
  the same reason the wheel leaves it alone. `zoom In` and `zoom Out` go
  through the wheel itself, so typing them and rolling it are one behaviour
  rather than two that have to agree.

  Answered once, where the viewport decides, rather than in each command — so
  the RPC bridge, the file-open fit and an extra pane opened straight onto a
  sheet all follow the same rule.

### Fixed

- The first right-click after a command finishes repeats it, instead of the
  second. Right-click is Enter, and Enter on an idle prompt has always meant
  repeat; the click that ends a command is taken by the command itself, so
  the one after it was already a gesture made on an idle prompt. Swallowing
  it meant the gesture did nothing the first time you made it.

- A long filename in the welcome screen's recent list is shortened rather
  than scrolled to. The dialog is a fixed width, so the name could never be
  given room — it could only push a horizontal scrollbar into the bottom of
  the card and ask you to drag it sideways. It now gives in the middle, where
  a file's own name is, rather than at the end, where its kind is; the whole
  path is still on the tooltip.

- Dragging out a rectangle no longer draws a line across it. `rectangle`,
  `box` and `clippingplane` all ask for an opposite corner while a ghost of
  the frame is already under the cursor, and all three were also hanging a
  rubber band from the first corner — which could only run corner to opposite
  corner, straight through the middle of the shape it was meant to be helping
  you place. The number that band carried was the length of that diagonal;
  it now reads the two sides instead, at the corner you are dragging, in the
  units they are being drawn in and on the plane they are being drawn on. A
  band that is still the line being drawn — `line`, an arc, a circle's radius,
  the height of a box — is untouched.

- The welcome screen stays above the window it opened over, on macOS and
  Windows. It asked for a plain window type of its own on every platform, which
  is what Linux needs — GNOME glues a dialog to the main window otherwise — but
  everywhere else nothing was gluing it to anything, so all that bought was a
  window that could fall behind the one it belongs to. It now goes through the
  same rule the file picker and the settings panel do, which asks that only
  where it is needed and centres the screen over the window either way.

- A drawing saved by a newer build opens in an older one. Detail frames and
  annotations were rebuilt from the file by handing it straight to the class,
  which meant the file had to name exactly the fields that build had. It never
  will for long: the moment a field is added — a detail's section plane, a
  note's style — a sheet saved by the newer build stops opening in the older
  one, and not with the new field missing but with an error and no drawing at
  all. One stray key cost you the whole file.

  A field this build has never heard of is now let go, and a field the file
  never mentions takes its default. It is let go rather than kept, so that the
  next save does not write back something this build never drew and claim to
  have meant it — which does mean a sheet saved by an older build loses what
  that build could not read. Losing a field there is no way to draw is a small
  loss; refusing to open the drawing is a total one.

- A detail you have stepped into is a window into the model, and drawing through
  it works like one. Two things stopped it. The construction plane inside a
  detail was still the world plane, so a rectangle drawn in a front, side or
  back view had both of its corners on one line of that plane and came out
  degenerate — nothing was made and the command reported an error — while a
  circle, an arc or an ellipse came out lying flat in world XY, edge-on to the
  view it was drawn in, which also looks like nothing was made. The plane inside
  a detail is now the plane the detail looks at, which is where its picks land
  already, so everything built on a plane — rectangles, circles, arcs, polygons,
  the direction an `extrude` goes, the axis a `revolve` turns about — is built in
  the view you are looking at.

  And a command that is waiting for a point never saw the double-click that
  steps into a detail: the press picked a point before the second click arrived,
  so the clicks meant as a way in landed on the paper and drew there instead. On
  a sheet, a click that lands on a detail while a command wants a point now steps
  into that detail and says so, and the clicks after it draw through it. A click
  on the detail you are already in is a point, as it was, and a command that
  wants paper millimetres — `text` and the dimensions — is not diverted into a
  detail by one.

  Geometry drawn in a top or bottom view also comes out level now. Those views
  are aimed a tenth of a degree off vertical so the camera basis cannot
  degenerate, and a line drawn through one used to inherit that lean; the basis a
  detail measures geometry in is now squared to the axes it is a whisker from,
  while the camera keeps its tilt.

- The preview of what a command is about to make is drawn on a sheet, and in
  technical display mode. `rectangle` on a sheet showed a single line from the
  first corner to the cursor and no rectangle — and so did `circle`, `arc` and
  `ellipse` — because a sheet drew the rubber band and never asked for the shape
  at all. Technical display mode in the model had lost it the same way, for every
  command that previews one, `box` and `extrude` included. Both are drawn by one
  call now, so a paint path cannot pick up one and forget the other, and a
  preview of model geometry drawn inside a detail comes back out through that
  detail rather than sitting on the sheet at the model's own numbers.

- A preview is cleared from every pane it was drawn in. It was set on all of
  them and cleared on one, so in a split view the panes you were not working in
  kept the last ghost of a finished command.

- Edges stop going missing. A shape's edge list was de-duplicated on a key that
  described nothing: OCC hands back a fresh wrapper object each time it is asked
  for an edge's underlying shape, and the key was that wrapper's address. So a
  freed address handed out again for the next edge read as a duplicate, and one
  of two different edges silently disappeared — a box that printed without its
  top edge, a rectangle that drew with three sides, free points in a compound
  that went unplotted. Rare, and it moved around, because it depended on
  what the allocator handed out. The edge itself is the key now. Shared edges
  are also de-duplicated for real for the first time, so a solid's linework is
  drawn once rather than once per face it belongs to.

- Drawing inside a detail draws in the model, where the detail is looking. A
  sheet has two spaces on it — the paper is millimetres, a detail is a window
  onto the model — but a pick used to be paper millimetres either way, and
  every command that draws believed it had been handed a model point. So a
  `line` on a sheet quietly put a curve in your *model* at the paper's
  coordinates, and doing it inside a detail did the same thing rather than
  drawing where the detail was pointed. Now a pick inside a detail comes back
  as the model point that detail shows, on the plane it looks at, and the grid
  snaps in model units there because a round number belongs to the geometry
  being built and not to the paper it is seen through. The rubber band and the
  length readout come back out through the same window, so they land on the
  geometry you picked from instead of at the model's own numbers on a sheet
  measured in millimetres. Typing a coordinate inside a detail still means the
  model coordinate you typed; it is the cursor that needed translating.

- On bare paper, a command that needs a model point says so instead of
  guessing. There is no model point out on the paper, and answering with
  millimetres was how the geometry ended up in the model at the paper's
  numbers. Each command now declares which space its points are in, so a `box`
  or an `extrude` stops at the prompt and names both ways on — double-click a
  detail to work inside it, or annotate the sheet with `text`, `dim`, `leader`
  or `hatch` — while `text`, `dim` and the rest of the paper commands are
  unaffected, inside a detail as much as out, and the curve commands draw on the
  paper instead (see Added). The refusal happens at the point
  prompt rather than at the command, so `zoom` still offers Extents, In, Out
  and Selected on a sheet and only declines its Window.

- The length readout appears while you draw on a sheet. It was positioned with
  the model camera, which is not what is on screen there, so it went wherever
  that camera happened to be looking. It now sits by the cursor on the paper,
  and a leg is measured where it was drawn: in model units through a detail, in
  millimetres on the paper itself, whatever units the model is drawn in.

## 0.5.5 — 2026-07-30

### Added

- You can drag a selection on a layout sheet, and pick more than one thing at a
  time. Dragging on empty paper sweeps a band out of it: left to right takes
  what it wholly encloses, right to left takes anything it touches, the same
  hand as in model space, so the habit carries between the two. Shift or Ctrl
  adds to what is already picked, whether you click or sweep, and Escape drops
  the lot. Dragging any one of the picked items moves all of them, Delete
  removes all of them in a single undo step, and the status bar counts what is
  picked on the sheet instead of reporting the model selection — which was
  always `0 selected` there, and was most of why picking on a sheet looked
  broken even though clicking a detail had always selected it. Resize grips
  still belong to a lone detail, since dragging one corner of five rectangles
  would have to mean something for the other four and it does not.

- A detail frame's corners are things you can pick, not just handles you can
  drag. Select a detail and click one of its gold grips: the corner fills dark
  to say it is chosen, and `move` then puts it at typed paper millimetres
  instead of wherever your hand lands. A corner is where two edges meet, so
  moving one alone stretches the frame in both directions; Shift-click the two
  corners of an edge and that edge travels; take all four and the whole detail
  does. Dragging works on the whole picked set too, so a grip drag can now move
  an edge. With no corner picked, `move` on a sheet moves whatever else is
  picked there — details and annotations alike, in millimetres on the paper.
  Escape lets go of the corner first and the detail second, and none of it
  touches the model.

- The command line finishes the name for you. Type `deta` and the box reads
  `detail`, with the letters you did not type selected, so Enter — or a
  right-click in the viewport — runs the whole command instead of reporting
  `Unknown command: deta`. Tab cycled through the matches before this, but
  cycling is invisible until you press it and nobody presses a key to find out
  whether it does anything, so in practice every command had to be typed out in
  full. The other matches are listed above the prompt; Up and Down walk them
  while the list is up and go back to walking the history when it is not, Tab
  still cycles, and clicking one runs it. What was run lately is guessed first
  and the plain command comes before the variants built on it, because
  alphabetical order offers `tolerance` to someone typing `to`. A name that is
  already a command is never quietly extended — `line` does not become
  `linetype` under your fingers, and `l` stays the alias for line rather than
  turning into `layer` — nothing is guessed over a backspace, and nothing is
  guessed at all while a command is asking for a value, where the words belong
  to the command and not to the registry.

- Mouse chords: a mouse button held with modifiers can now run any command,
  the way a key already could. Bind one in *Settings → Shortcuts* or write it
  straight into settings — `"mouse": {"chords": {"ctrl+shift+mmb":
  "zoomselected"}}` — and Ctrl+Shift with a middle click zooms to what's
  selected. It fires on a click, not on the press, so the same keys held
  through a drag still orbit and pan; the middle and right buttons can be
  bound, the left one being busy selecting. Order and spelling are yours to
  choose: `ctrl+shift+mmb`, `mmb+ctrl+shift` and `shift+ctrl+middle` are one
  binding, so nobody has to guess the house style. Nothing is bound out of
  the box, so the mouse behaves exactly as it did until you ask otherwise.
  Keys and chords now share one Settings page, since both answer the same
  question and which device a binding lives on is a poor thing to have to
  guess at.

- `--version` (and `-V`) on every command: `serp3d`, `serp`, `serp3d-batch`
  and `serp3d-mcp`. An installed build is one opaque file — an AppImage, a
  .dmg, an .exe — and until now the only place the version appeared was the
  splash screen, so answering "which build is this?" meant launching the
  whole app. `serp3d` and `serp3d-batch` answer before Qt or the geometry
  kernel is loaded, which matters because you reach for `--version` when a
  build is misbehaving, and a build broken enough to ask about may not
  survive importing 150 MB of OpenCASCADE to tell you.

### Fixed

- Placing a detail view on a layout no longer opens copies of the
  application. Hidden-line removal runs in a worker process, because OpenCASCADE
  can crash on a drawing seen edge-on and losing one detail beats losing the
  session. The worker was started as `sys.executable -m serpentine3d.core.hlr`,
  and in an installed build `sys.executable` is the application, not python:
  the flags meant nothing to it, so it did what it does when it is handed
  arguments it cannot read — it opened a window. The copy never answered, the
  drawing sat waiting on a pipe with no timeout, and the next repaint started
  another one. Reported as a crash, and on a machine with a few gigabytes to
  spare that is how it ends. The worker is now named properly — the interpreter
  inside the bundle where there is one, otherwise the app re-run with a flag it
  answers before it loads any of the graphics stack — a build with no way to
  start a worker at all does the work in-process instead of launching anything,
  and a worker that stops answering is given up on rather than waited for.

- The Settings window can be moved on its own again. GNOME attaches modal
  dialogs to their parent, so Settings was pinned to the middle of the
  drawing it was about and dragging it dragged the whole application along
  behind it — no way to put the panel beside the model and watch a setting
  take effect. Four places had already met this and each dodged it privately;
  Settings, opened the same way, never did. The dodge now has a name and one
  home, and the rule that no dialog is glued to the window that opened it is
  checked for every dialog the app puts on screen rather than remembered a
  fifth time.

- Dragging with the gumball no longer occasionally leaves the drawing
  behind. The object really did move — the gumball sat where it now was,
  and nudging it again made the picture catch up — but the shaded faces
  went on being drawn at the old position. What is uploaded to the graphics
  card was remembered against the *address* of the display mesh it came
  from, and an address is not an identity: moving something builds it a new
  mesh and drops the old one, and CPython hands the freed address straight
  back out. Measured, a new mesh lands on a dead one's address 49 times out
  of 50 in a tight loop, and about 1 time in 20 across a real move, where
  meshing allocates other things in between — which is exactly why it
  happened sometimes and would not reproduce on demand. So the question
  "are these still the right buffers?" was answered yes about a mesh that
  no longer existed. It also explained the odd way it looked: sub-object
  highlights are rebuilt from the geometry every frame, so the yellow was
  at the new position while the grey box behind it was still at the old
  one. Display meshes now carry a serial number that is never reused.

- Editing something while it is still being meshed no longer strands it as
  a wireframe box. Anything heavy enough is meshed on a worker and drawn as
  its bounding box in the meantime; that work was tracked per object, so an
  edit landing mid-build looked like work already in hand. Nothing then
  meshed the new shape, and the box standing in for it stayed where the old
  shape had been. It is now tracked per shape, so replacing the geometry
  queues the new one and moves the placeholder with it.

- Zoom Selected now fills the viewport with what you selected, instead of
  leaving it small in the middle. It framed the *sphere* around the
  selection in the *vertical* field of view and then backed off another
  15%, and all three parts of that gave away room: the sphere around a box
  is half its diagonal where the box on screen is only about half its
  height, the window is wider than it is tall so the sides went unused, and
  the 15% came on top of both. A wide flat model — a set, a floor plan,
  most of what anyone zooms to — came back reaching under half the frame in
  each direction, so filling about a quarter of the picture. It now puts
  the eight corners of the selection on the camera's own axes and stops at
  the distance where the outermost one reaches the edge, reading the shape
  of the window as it goes. Zoom Extents and the zoom window use the same
  fit, so they frame the same way.

- Opening a big file no longer spends seconds redrawing panels nobody has
  looked at yet. Every object added announced itself, and two of the things
  listening answer by reading the whole scene — the layers panel rebuilds
  its tree and counts what is on each layer, the status bar counts the
  objects. So importing n objects meant n walks of a scene on its way to
  holding n of them, and the cost of adding one grew with how full the
  scene already was: 0.08 ms into an empty scene, 0.71 ms into one already
  holding 4000. On the 522 MB cave file that was 7064 announcements and
  3.1 seconds of the open. Nothing wanted the states in between. Imports,
  arrays and paste now make the whole change and announce it once — 3.1
  seconds to none — and the announcement is still sorted by kind, so a
  panel that only asked about layouts is not woken by objects arriving.

- Orbiting and panning with a lot selected is no longer slower than orbiting
  with nothing selected. On a 522 MB cave file a frame took 121 ms with
  nothing selected and 1092 ms with all 7064 objects selected — nine times
  slower for a view change that has nothing to do with what is selected. Two
  things were walking the whole selection every frame. The draw loop asks
  "is this one selected?" once per object, and the answer was found by
  reading the selection rather than indexing it, so a frame cost objects
  times selection: 190 ms of it. The gumball worked out where to sit by
  taking the bounding box of every selected object again, which is about
  100µs an object and was 747 ms — and it did it a second time on every
  mouse move, for the hover test. Objects now remember their own bounds
  until their geometry is replaced, and the selection is indexed as well as
  ordered. Selecting the whole drawing now costs 0.1 ms a frame rather than
  971.

- Opening a drawing with a survey scan in it no longer freezes the window
  after the file has finished loading. The viewport already kept heavy
  tessellation off the thread that draws, but meshes skipped that check
  entirely on the grounds that they convert instantly — true of the couple
  of hundred small ones in a drawing, and false of a scan. Arriving as a
  mesh is not arriving ready to draw: Rhino's own vertex normals cost 36µs
  each to read, 239 s for one 6.6-million-vertex object, so the shading is
  worked out from the geometry instead, and that takes ten seconds. On a
  522 MB cave file two such scans held 13.2M of 16.8M vertices and cost 26
  of the 29 seconds the window spent unresponsive. Meshes past 20,000
  vertices now build in the background behind a bounding box like any other
  heavy shape, which moves 24 of those 25 seconds off the drawing thread —
  and the two scans overlap rather than taking turns, so they cost 12
  seconds between them rather than 22.

### Internal

- The rule that what is drawn must be the geometry the scene holds is now
  stated once and checked, rather than relied on. Three bugs in a row were
  the same shape — the model changed and the picture did not follow — and
  each was found by eye, on one command, by luck. Thirty-eight editing
  sessions now run against the invariant, each of them three times over:
  as the edit happens, across undo and redo, and again with everything
  treated as heavy enough to mesh in the background with the queue held
  back, so the edits land on geometry that is still being built. The check
  is proved able to fail by putting each of the two original bugs back and
  watching it catch them, and a scenario that edits nothing is a failure
  rather than a quiet pass.

## 0.5.4 — 2026-07-29

### Added

- Direction lock, on `Tab`. While a command is asking for a point, `Tab`
  freezes the direction you are pointing in so the cursor only sets how far
  along it to go — aim once down the wall you are continuing, then type the
  length. Ortho already did this for the four CPlane directions; this does
  it for the direction you are actually in, which is the case ortho misses.
  `Tab` again releases it, and it lapses on its own once the command moves
  on to the next point. As in Rhino it holds the whole line, so you can
  still cross back over the base point and pick the other way along it.
- An isometric view, on `F5`, the View menu, the viewport's view chip and the
  `isometric` (`iso`) command. It looks from the same corner Rhino's
  `SEIsometric` does, at the one tilt that foreshortens all three axes
  equally, so a cube reads as a cube and you can measure along all three
  directions off the same picture. Detail views on a layout can use it too.

### Changed

- Big meshes are made ready to click on about a third faster. Both the pick
  index and an object's bounding box were read with a reduction that walks
  memory in strides rather than straight through; on the 522 MB survey this
  is measured against, indexing everything that wants an index went from
  3.17 s to 2.08 s, and a click that has to build its own index first went
  from 2.87 s to 1.86 s. Nothing about which object you get has changed.
- The MCP server runs on `mcp` 2.x. 0.5.3 capped the dependency below 2.0 to
  stop fresh installs picking up a release the server could not import; the
  server is now written against 2.x's `mcp.server.mcpserver` and the cap is
  gone, so `serp3d-mcp` installs alongside the current SDK rather than
  holding an MCP client back to last year's. The tools, their names and their
  arguments are unchanged — nothing a client already talks to has moved.
  `httpx`, which the AI assistant uses directly, stays declared in its own
  right now that `mcp` no longer brings it along.

### Fixed

- Blocks come in from a `.3dm`. An instance imported as nothing at all, and
  the definition it placed imported as loose objects sitting at the origin, so
  a drawing that placed one block fifty times gave you one ghost copy in the
  wrong place and none of the fifty. Serpentine3D has no block object of its
  own, so an instance now arrives as its content moved into place — the trade
  Rhino's own Explode makes. Blocks inside blocks are placed through every
  level, a member keeps its own layer and material, a member set to take its
  colour from its parent takes the instance's, and the pieces are named after
  the instance that placed them so you can find them again. Both import paths
  do it, the single-process one and the pool of processes a large file goes
  through.
- An unevenly scaled object keeps its shape. The transform everything went
  through only holds similarities, and handed a matrix it could not express it
  did not refuse — it quietly rounded to the nearest one it could, so a block
  stretched 1x1x3 came back a cube of the same volume.
- Clicking an edge picks the one in front. Edges were ranked by how near they
  fell to the cursor on screen and by nothing else, so an edge on the far side
  of a model could take a click away from the one drawn over it, and the only
  way to reach the near one was to hunt for a spot where the far one happened
  to be further off in 2D. Edges within a few pixels of each other now count
  as equally aimed at, and the front-most of those wins.

## 0.5.3 — 2026-07-29

An import release, and both halves of it came from one person opening their
own Rhino files. A 65259-object survey took about fifteen minutes to open
([#3](https://github.com/chisomobanzi/Serpentine3D/issues/3)), and when it
opened it had none of its colours
([#4](https://github.com/chisomobanzi/Serpentine3D/issues/4)). Neither was the
machine's fault: the first was rhino3dm's Python binding being read one
attribute at a time on one core, the second was the importer reading an
object's layer and ignoring everywhere else Rhino keeps a colour.

The rest is about not needing to know a number before you can draw one. Twelve
commands that would only take a typed distance now take a drag with a live
preview of the result, and the length reads out beside the cursor as you pull.

- **A fresh install stops picking up an MCP release we do not run on**: `mcp`
  2.0 renamed `mcp.server.fastmcp` and swapped `httpx` for `httpx2`, so any
  install resolving `mcp>=1.0` got a server that will not import and lost the
  HTTP client the AI assistant talks through. `mcp` is now capped below 2.0
  until the server is ported, and `httpx` — which we import directly — is
  declared instead of being borrowed from someone else's dependency list. A
  test now fails on any third-party import the project never asked for.

- **Every distance in the model can now be drawn with the mouse**: a torus'
  tube radius, a wall thickness, a fillet radius, a push/pull depth, a contour
  spacing, an array step, a curve extension, a text height — all of them used
  to be a number you had to know before you could see anything. Each is now a
  drag with a live ghost of the result, and typing the number still works
  exactly as before. Where the distance has a side to it (offsets, push/pull,
  contours) the cursor is pinned to the line being measured, so the number
  beside the cursor is the number the click will use.

  Distances on things already in the scene are measured off the geometry
  itself rather than from thin air: a 1 mm wall on a 100 mm box is a 1 mm
  drag, not a drag from the origin. Two commands were reordered so the pick
  that makes a preview possible comes first — `fillet` asks for the corner
  before the radius, and `textobject` asks for the text and its position
  before the height.

- **New commands are held to that standard by the test suite**: the tests read
  every command's source and fail if a prompt asks for a distance in the model
  that only the keyboard can answer, if a drag has nothing to show while you
  make it, or if a signed drag lets the cursor wander off the line it is
  measuring. Prompts that genuinely cannot do better carry a written reason
  next to the exemption.

- **The distance you are drawing reads out at the cursor**: pulling out a
  line, a circle's radius or a move now shows the length of the open leg in a
  small label beside the cursor, in the document's units. It follows the
  snapped point rather than the raw mouse, so the number agrees with the point
  the click will actually place — and it disappears the moment the command
  ends. Asked for on the Rhino forum.

- **Snaps work on the curve you are still drawing**: a polyline is not in the
  scene until you finish it, so it offered no snap points at all — you could
  not close it back onto its own start, or bring a later leg down onto an
  earlier vertex. End and Mid now see the legs already picked. The point you
  are pulling from is deliberately left out: it sits under the cursor the
  moment you place it, and offering it would glue every new leg to nothing.

- **The build stops shipping a package that no longer exists**: renaming
  `serpentine` to `serpentine3d` left the old tree behind in setuptools'
  staging directory, which is never cleaned out but is zipped into the wheel
  wholesale — so every build since the rename also installed 73 files of dead
  code under the old top-level name. All three installer builds now rebuild
  staging from scratch, and the AppImage build fails outright if the finished
  bundle carries a top-level package we did not intend to own. Nothing was ever
  published to PyPI, and the .exe and .dmg were unaffected because PyInstaller
  takes only what the entry script imports — but that was luck, not design.

- **...and on every other command that takes more than one point**: the end of
  an arc could not find the arc's start, and neither could the third pick of a
  box, a dimension or an angle. The points a command has taken are now tracked
  as it takes them instead of each command having to volunteer them, so End
  works across all of them. Midpoints stay with the curves that draw a
  connected run — halfway along a box's diagonal is not a feature of anything.

- **The AppImage runs the code it ships**: it started with `python -m`, which
  puts the launch directory first on the import path, so opening it from a
  folder that happened to contain a `serpentine3d/` directory ran that code
  instead of the bundled build — silently, with no error. It no longer takes
  anything from the launch directory. The build also cleared its own stale
  wheel from pip's cache: because the version string only moves at release
  time, rebuilds between releases were shipping the previous build's code.

- **Rhino files open across every core**: a 65259-object `.3dm` took about
  fifteen minutes to open on a 22-core machine, and the machine was idle for
  almost all of it
  ([#3](https://github.com/chisomobanzi/Serpentine3D/issues/3)). The cost is
  not the geometry kernel: it is rhino3dm's Python binding, where reading one
  float off a point costs 11 µs and reaching one mesh vertex costs 25 µs,
  against 0.25 µs for a plain Python attribute. A survey mesh has millions of
  vertices, so mesh reading alone was 90% of an import — and it is Python-side
  work, which holds the GIL, so no amount of threads would have moved it.

  Objects convert independently, so they now convert in parallel processes.
  Three details are what make that a fix rather than a disappointment. Workers
  are forked from the process that read the file, so they inherit the model
  copy-on-write instead of each paying ten seconds and a private copy to open
  it again. Objects are dealt out interleaved rather than in blocks, because a
  drawing keeps its meshes together and a block split hands one worker every
  expensive object. And the reader itself is a separate, thread-free process,
  because the app cannot fork: its tessellation threads hold locks a forked
  child would inherit already locked.

  Sharing objects out, though, means a drawing opens no faster than its
  dearest single object. The 522 MB cave survey ends in two meshes of 6.6
  million vertices; each took fifty seconds, and for forty-eight of them the
  dialog read "Converting object 11631 of 11759" while fifteen of the sixteen
  workers had nothing to do. A mesh past 200000 vertices is now read in vertex
  ranges by the whole pool rather than by one worker, which takes that object
  from 59.5 s to 6.2 s and the file from 77.6 s to 37.2 s.

  Progress and Cancel work exactly as before. Files under 8 MB stay on the
  single-process path, where starting a helper would cost more than it saves,
  and `SERP3D_IMPORT_WORKERS=1` forces it everywhere.

- **An imported object keeps the colour it was given**: Rhino takes an
  object's colour from one of four places — its layer, the object itself, its
  material, or the block it sits in — and the importer read the layer and
  nothing else. A drawing that colours objects individually, or by material as
  you would for anything meant to be rendered, arrived in one flat layer
  colour, which in Rendered mode looked like no colours at all
  ([#4](https://github.com/chisomobanzi/Serpentine3D/issues/4)). Object and
  material colours now come across, and materials arrive with them, so a
  transparent or glossy surface in the file is transparent or glossy here.
  Saving writes an object's own colour and its material back out, so opening a
  file and saving it no longer flattens it onto its layers.

- **Rendered mode shows the colour on the material**: an object carries two
  colours, the one it displays and the one on its material, and the ordinary
  way to set a drawing up for rendering is to leave every object on its layer
  colour and put the real colours on materials. Shaded mode is meant to show
  the layer and Rendered the material; we showed the layer in both, so a
  drawing whose layers were left at Rhino's default black rendered black
  ([#4](https://github.com/chisomobanzi/Serpentine3D/issues/4)). Surfaces in
  Rendered mode now take the material's colour where there is one, while edges
  stay on the colour the object displays. The glTF and USD exporters follow
  the same colour, since they were pairing a material's metal and roughness
  with a colour from somewhere else.

- **Imported meshes are shaded by their surface, not by their triangles**:
  Rhino stores a mesh unwelded — every face owning its own corners — so
  averaging face normals per vertex index averaged exactly one face and shaded
  every triangle flat. One survey object came out with 23870 distinct normals
  across 23369 triangles. Normals are now worked out by welding coincident
  corners and averaging the faces that meet within 30° of each other, each
  face weighted by the angle it occupies, so a curved wall is smooth and the
  rim at the top of it stays sharp. Rhino's own normals are in the file, but
  rhino3dm hands them over one attribute at a time — 239 s for one object's
  6.6 million — so they are computed instead.

- **Meshes stopped drawing a wireframe over themselves**: feature edges
  matched faces by vertex index, and an unwelded mesh shares none, so every
  triangle edge was called a boundary. One survey object produced 9.9 million
  of them — 238 MB uploaded to the card and redrawn every frame. Edges are now
  matched by position.

- **A broken macOS build now fails the build**: 0.5.2's `.dmg` was assembled
  from an empty app bundle and reported success, because the bundle died
  before writing its selftest report and the check read the file the previous
  release had left behind.

## 0.5.2 — 2026-07-28

A performance release, measured on one 522 MB cave survey: 5933 objects,
8.3 million triangles. It drew at 5.8 fps and took nearly five seconds to
answer a click. Both of those turned out to be work the app was repeating
rather than work the machine couldn't do.

- **Big scenes are workable again**: a 5900-object cave survey drew at 5.8 fps —
  slow enough that orbiting it was guesswork. Almost none of that was the
  graphics card. The draw loop asked the driver where each shader variable
  lived, by name, once per object per frame — 26000 lookups before a single
  pixel was filled, about a third of the frame — and re-sent the camera matrix,
  the display mode and the object colour for every object even when they hadn't
  changed since the object before. It also drew everything, including the
  five-sixths of the model behind you. Uniform locations are now looked up once
  per shader, values are only sent when they actually differ, and objects whose
  bounding box falls outside the view are skipped. An object now costs two GL
  calls to draw — bind its geometry, draw it — down from about seven. Draw
  order is unchanged, so coincident surfaces and transparency still resolve
  the same way.

  The other per-frame pass had the same shape. Before drawing, the viewport
  asks every object which dash style it uses, so it can notice when the answer
  changes — and that meant fetching the object's layer once per object, plus
  an `import` statement inside the loop that Qt's import hook turned into real
  work 5900 times a frame. A drawing has thousands of objects and a few dozen
  layers, so the layers are now read once per frame and the import moved to
  the top of the file. That pass went from 11.9 ms to 2.7 ms.

  Together: the cave went from **5.8 fps to 16.6 fps zoomed out, and 48 fps
  working inside the model**, where culling does the most good.

- **Clicking to select is immediate again**: in the 5900-object cave survey,
  picking an object meant a wait of about five seconds before it highlighted.
  Deciding what you clicked on means testing the cursor against geometry, and
  that test is linear in how much geometry there is, so the fix was to stop
  looking at nearly all of it.

  Three of the four passes over the drawing were pure overhead. Each object's
  bounding box was projected to the screen one object at a time, and each
  projection rebuilt the whole camera matrix from scratch — for a camera that
  cannot move part-way through a click. The matrix is now worked out once and
  reused until the camera actually moves, the boxes are tested in a single pass
  over the drawing, and objects wholly behind the camera are ruled out rather
  than tested, which working inside a model is most of the model.

  That still left the shape a survey file actually takes: two of those 5900
  objects are scanned meshes of 3.3 million triangles each, so narrowing the
  drawing to "the objects near the cursor" narrows it to the cave. Each big
  mesh now sorts its triangles and wireframe segments into a coarse grid once,
  with a bounding box per cell, and a click rejects cells by exactly the test
  that rejects whole objects. Working inside the cave, a click went from
  **4712 ms to 134 ms**. The sort takes a second or two per million triangles,
  so it happens on a background thread when the mesh first reaches the screen —
  never on the click that needs it. Box selection and sub-object (Ctrl+Shift)
  picking take the same route and got the same speed-up.

## 0.5.1 — 2026-07-27

A fix release, all of it from one real file: a 921 MB Rhino set design that
wouldn't open. Large imports now finish, say what they are doing while they
work, and can be cancelled — plus the dialog and shading problems that turned
up alongside, and the file-format filters from
[#2](https://github.com/chisomobanzi/Serpentine3D/issues/2).

- **Large Rhino files finish importing**: a 921 MB set-design `.3dm` (17802
  objects, 1900 of them polysurfaces totalling 42k faces and 78k edges) never
  came back at all. Each face rediscovered which edges bound it by testing
  every edge in the brep — about 1.1 billion surface projections — and the
  fallback that splits an untrimmed face handed OpenCASCADE's boolean engine
  the whole edge list too, one such face taking 62 seconds. Edges are now
  pruned by bounding box first, and each stage gets only the edges it can
  actually use. The worst polysurface in that file went from an estimated 103
  minutes to 3.5, and the file as a whole now loads in about half an hour
  (13492 objects, 2.1 GB peak). Still slow, but finite — and now visible and
  interruptible while it runs.

- **Import shows what it is doing, and can be cancelled**: opening a big file
  no longer just stops repainting with no way out but killing the app. A
  progress dialog appears once the work is slow enough to warrant one, names
  the object (and, on a large polysurface, the face) being converted, and
  Cancel stops it — leaving the scene exactly as it was. Large meshes report
  as they convert too: the same file holds four over 1.5 million faces, each
  21 seconds in what used to be one uninterruptible call. That conversion also
  got about a fifth quicker on the way — it was re-resolving the mesh's face
  list once per face — so the progress costs nothing.

- **The progress dialog moves on its own**: dragging the "Opening" dialog
  dragged the main window with it. Under GNOME's `attach-modal-dialogs` a
  dialog-type window is glued to its parent; this one now asks for a normal
  window type, as the file and STL-quality choosers already did, and places
  itself over the middle of the main window rather than wherever the window
  manager felt like putting it.

- **Black objects are visible in shaded mode**: shading multiplies the object's
  colour, so an object on a black layer had nothing left to shade — it came out
  flat black against a viewport background that is itself nearly black, and the
  only way to see the model was to change the layer colour. Dark fills are now
  lifted clear of black, more the darker they are, the way Rhino keeps
  black-layer objects legible. Hue is preserved and colours that are bright
  enough already are untouched, so a dark blue stays blue and nothing else
  changes. Only the fill is lifted: edges keep the object's true colour, so a
  black object still draws black wireframe over its surface.

- **Rhino import no longer crashes on breps with unconvertible faces**: when a
  face can't be rebuilt as an exact surface, the importer falls back to its
  render mesh — but then handed that mesh to OpenCASCADE's sewer along with
  the real faces, so one bad face killed the whole file (`Add(): incompatible
  function arguments ... MeshShape`). Exact faces and mesh fallbacks are now
  kept apart, so the rest of the object still comes in as real geometry.

- **File dialogs list every supported format** ([#2](https://github.com/chisomobanzi/Serpentine3D/issues/2)):
  Open/Import were missing **Rhino `.3dm`**, DXF and SVG — all of which import
  fine — while offering `.3mf`, which can only be exported; Export was missing
  `.3dm`, DXF, glTF and USD. One shared filter string was used for both
  directions. Filters now derive from `fileio`, so the chooser can't drift from
  what the app can actually read and write.
- **Open/Import default to "All supported"**: one entry listing every readable
  format, selected by default, so you no longer have to know which format
  dropdown a file hides behind. Export is the opposite case — the filter *is*
  the format choice — so it lists real formats only (no "All files"), and a
  filename typed without an extension now takes the selected format's
  (`part` → `part.stl`) rather than failing to export.

## 0.5.0 — 2026-07-22

The "interchange" release: real interoperability with the rest of the 3D
world — FBX, STL and 3MF in and out — plus print-readiness checks, Rhino-style
linetypes and draw order on drawing sheets, and a full documentation site.

- **FBX import/export**: pure-Python, mesh-based FBX in both directions;
  exports **binary** FBX so Blender, Maya, Unreal and Unity import it cleanly.
- **STL for 3D printing**: import and export with **mesh-quality presets**
  (deflection settings) so you choose how finely exact surfaces are sampled;
  the quality dialog is untethered from the main window (GNOME fix).
- **3MF export**: modern print format alongside STL.
- **printcheck**: 3D-print readiness analysis — flags problems before you
  send a model to the slicer.
- **Linetypes on sheets**: dashed / dotted / hidden / center line styles
  (Rhino parity), with hidden-line removal now computing per-shape visible
  edges so dashed solids hide correctly in layout export (PDF/SVG).
- **Draw order**: bring-to-front / send-to-back (Rhino parity).
- **Drafting sheets**: a `+` button on the bottom tab bar to add a sheet.
- **Command line**: right-click runs the typed command (Rhino-style).
- **Documentation site**: a full MkDocs (Material) site — Diátaxis-structured
  tutorials, how-to guides, reference and explanation — published to GitHub
  Pages, with a landing page covering the headless/batch workflow, downloadable
  sample scenes, and privacy-friendly (cookieless) analytics.
- **Linux polish**: modal dialogs and file choosers untethered from the main
  window (GNOME attach-modal-dialogs), using Qt's own sized file dialog.

## 0.3.0 — 2026-07-16

The "daily-driver" release: everything learned from real playtesting,
plus the rebrand.

- **Live everywhere**: creation commands previsualise as you pick (box
  grows to the cursor, cylinder/sphere/arc ghost-follow); Rhino-style
  reference-point transforms (scale/rotate by grabbing a point and
  dragging it home) with live previews on move, copy, mirror, extrude
  and arrays.
- **Gumball, finished**: drag or click-and-type exact distances/angles/
  factors with a live readout, grid snapping, Alt-copy — and a hard
  crash fixed (OCCT null-surface segfault when scaling a second axis).
- **Right mouse button**: Enter during a command (finishes selections,
  accepts defaults), repeat-last when idle, drag still orbits; commands
  now terminate cleanly when done (a bubbled Return used to re-run
  them instantly).
- **Viewports**: dockable/floatable extra viewports — model space and a
  paper sheet side by side; zoom tools (zoomselected/zoomwindow/zoom).
- **New commands**: orient/orient3pt, closecrv, clipping planes
  (gumball-movable section planes), selection filters (F6), pipe,
  point/divide, dupborder/dupedge, untrim, edgesrf, extractisocurve,
  seldup, purge, what, boundingbox, viewcapture to file/clipboard,
  back/left/bottom views, osnap toggles, command macros.
- **Rhino import**: aliases *and* keyboard shortcuts from a real Rhino
  8 settings file map onto Serpentine3D equivalents (62/88 in the
  reference setup), with user shortcuts overriding built-in keys.
- `dot` — Rhino-style model-space annotation dots: camera-facing label
  bubbles anchored to 3D points, constant screen size, selectable,
  saved in `.serp`. Copies, mirrors, arrays and orient now carry
  object colour, material, annotation and group across (`add_from`).
- Daily-driver command batch: `pipe` (round-corner tube along any rail,
  capped or open), `point` / `divide` (point objects with viewport
  markers, picking, snapping and `.serp` round-trip), `dupborder` /
  `dupedge` (extract naked borders or Ctrl+Shift-picked edges as
  curves), `untrim` (Holes/All modes), `edgesrf` (Coons patch from
  2–4 connected curves), `extractisocurve` (U/V/Both at a picked
  point), `seldup`, `purge` (empty layers + unused blocks) and `what`
  (object report: kind, layer, measures, bbox, validity).
- Renamed to **Serpentine3D** across the board (after Rhinoceros3D /
  Rhino3D): Python package `serpentine3d`, CLI `serp3d` /
  `serp3d-mcp` / `serp3d-batch` (`serp` kept as a convenience alias),
  desktop entry + icon + `application/x-serpentine3d` MIME type, data
  dirs `~/.serpentine3d` and `~/.config/serpentine3d` (pre-rename dirs
  migrate automatically on first launch), plugin entry-point group
  `serpentine3d.plugins`, drop-in hook `serpentine3d_plugin(ctx)`,
  env vars `SERP3D_*`, AppImage `Serpentine3D-x86_64.AppImage`.
  `.serp` files keep their extension; files saved before the rename
  still load.
- Desktop integration (`packaging/install-desktop.sh`): launcher,
  icon, `.serp` file association; MIT licence; `examples/hero_scene.py`.

## 0.2.0 — 2026-07-14

The "documentation and depth" release: nine feature waves on top of the
0.1 core.

### Modelling
- Sub-object selection (Ctrl+Shift+click edges/faces) feeding
  `filletedge` (smooth chains, variable start/end radii),
  `chamferedge` and `pushpull`.
- Deformers: `twist`, `taper`, `bend`, `flow` (curve-to-curve with
  rotation-minimizing frames).
- `extend`, `matchcrv` (G0/G1), curvature combs (`curvaturegraph`),
  `draftanalysis` display mode, `zebra`, false-colour curvature.
- Native mesh objects: OBJ/3DM/DXF meshes import instantly without
  sewing, transform, export and round-trip through `.serp`;
  `meshtobrep` / `breptomesh` convert both ways.
- Central tolerance policy (`core/tolerance.py`).

### UX
- Clickable command option chips, settable any time (`Cap=Yes`,
  `BothSides`, `Style`...), Rhino-style `Name=Value` typing.
- Live ghost previews while typing values (extrude, offsetsrf).
- `help` command + F1 searchable command browser; arrow-key nudge
  (Shift ×10, Ctrl ×0.1); scroll zoom anchors under the cursor.
- Gumball manipulator, settings dialog, osnap bar, mouse remapping,
  Rhino alias/shortcut import (0.1.x, polished here).

### Drafting
- Annotations on sheets are selectable, draggable, deletable and
  editable (`annotedit`); detail frames move/resize with grips.
- Associative dimensions anchored through detail views.
- Named annotation styles (`dimstyle`), multiline text, click-region
  hatching from detail linework, `sheetindex`, per-sheet revision
  tables.

### Performance
- Background tessellation with AABB placeholders for heavy shapes.
- Picking prefiltered by projected bounds; granular scene
  notifications keep panels quiet during sheet edits.
- Screen-space wide-line shader (llvmpipe-safe) + per-layer
  lineweights on screen.

### Rendering & viewports
- `4view` quad layout (Top/Front/Right/Perspective, all live).
- Per-object materials (metallic/roughness/opacity) with presets,
  exported to GLB PBR and bound UsdPreviewSurface in USDA.
- `rendered` display mode: studio lighting, ground shadow, sorted
  transparency.

### Robustness & platform
- `.serp` v2: atomic zip container with metadata + thumbnail; v1 still
  loads.
- Record history: `recordhistory` makes loft/extrude/revolve rebuild
  when their input curves change; records persist and undo.
- Seeded fuzz tests and an HLR crash corpus against the isolated
  hidden-line worker.
- Plugin architecture: `~/.serpentine3d/plugins/*.py` or
  `serpentine3d.plugins` entry points; Plugins menu; `plugins` command.
- mkdocs documentation site (`docs/`), AppImage recipe
  (`packaging/appimage`), 160+ unit/integration tests + 24-check GUI
  E2E suite.

## 0.1.0 — 2026-07

Initial build: OCC-backed scene, generator command engine, viewport
with snaps/CPlanes/display modes, curves→surfaces→solids→booleans,
transforms, layers, undo, units (feet-inches), autosave + crash
recovery, STEP/3DM/OBJ/DXF/SVG/GLB/USD/PDF interchange, layouts with
HLR details, Python console + API + batch, MCP server, CI.

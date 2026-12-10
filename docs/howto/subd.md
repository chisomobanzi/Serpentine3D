# Model with Sub-D

A Sub-D is a smooth surface you shape by moving a rough polygon cage
around it. Where NURBS asks you to think in curves and patches, a Sub-D lets
you push, pull and extrude a few faces and get something organic: a cup's
handle, a fork, a door handle, a toy. Serpentine3D's Sub-D is Catmull-Clark
subdivision with Rhino's own rules at creases, darts and corners, so the
same cage makes the same surface in both, and Sub-Ds go to and from a
`.3dm` as Sub-Ds: cage, creases and corners.

## Make one

| Command | Makes |
|---|---|
| `SubDBox` | a box's cage, cut into `XCount` x `YCount` x `ZCount` faces |
| `SubDSphere` | a sphere, its surface fitted to the radius |
| `SubDCylinder` | a barrel; `Caps=No` leaves it an open tube |
| `SubDCone`, `SubDTorus`, `SubDPlane` | a cone, a ring, an open sheet |
| `MultiPipe` | smooth tubes along curves, joined where they meet, `Sides` faces round |
| `ToSubD` | a Sub-D from a mesh, a solid made of polygons, or a NURBS surface |

A box's cage is the box you drew, and its surface rounds off inside it. The
more faces a cage has, the more closely its surface follows it.

## Shape it

++ctrl+shift++-click a face, an edge (the lines drawn on the surface are
the cage's edges) or a vertex. The cage appears, with what you hold in
gold, and the gumball stands on it:

- the **arrows** move what you hold, and the surface follows;
- the **rings** turn it and the **boxes** scale it;
- ++ctrl++ on an arrow, or the box at its tip, **extrudes** a face: walls
  grow behind it as you drag.

`Move`, `Rotate`, `Scale` and `Mirror` take what you hold the same way.

`PointsOn` (++f10++) shows every cage vertex to drag. ++tab++ toggles
between the smooth surface and the cage itself (`SubDDisplayToggle`).

## Commands on what you hold

| Command | Does |
|---|---|
| `Crease` | makes held edges sharp (Enter), or softly sharp for a number of steps; held faces crease their outline, held vertices become corners |
| `RemoveCrease` | smooths them again; with whole Sub-Ds selected, every crease |
| `ExtrudeSubD` | pulls held faces out by a distance, or grows held open edges |
| `InsertEdge` | cuts a new edge loop round the ring of quads across a held edge |
| `Bevel` | turns held edges into strips, so the surface turns those corners tighter |
| `Bridge` | joins two held faces with a tube that curves out of one and into the other |
| `Inset` | puts a smaller face inside each held face |
| `MergeFaces`, `Dissolve` | makes faces one polygon, or takes edges out |
| `Fill` | closes the hole a held open edge is on |
| Delete | takes out held faces, and the faces round held edges and vertices |

And on whole Sub-Ds: `Reflect` mirrors a half and welds it on the plane,
`OffsetSubD` gives an open Sub-D a wall with a rim, `Subdivide` makes the
cage finer without changing the surface, and `Join` welds Sub-Ds into one.

## A cup in four steps

1. `SubDCylinder` with `VerticalCount=5`.
2. Hold the top face and press Delete: now it is open.
3. Hold two faces one above the other on its side and run `Bridge`: the
   handle.
4. `OffsetSubD` a few millimetres: the wall, with a rounded lip.

## Into NURBS

`ToNURBS` turns a Sub-D into NURBS faces sewn together, and into a solid
when it is closed, so it can meet the rest of the model in booleans and
fillets. Wherever the cage is a regular grid of quads the NURBS is the Sub-D
exactly; within a little of a vertex with three, five or more edges it is
within about a ten-thousandth of the object's size, and the command says
how far. STEP export, `Make2D`, the Technical display and sheet details use
this NURBS form for you.

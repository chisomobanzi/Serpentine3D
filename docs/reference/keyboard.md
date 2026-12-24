# Keyboard & mouse

Serpentine3D is command-line first, but the mouse and shortcuts cover
navigation, selection and the common operations. Everything here is
remappable in *Settings → Shortcuts* and *Settings → Mouse*.

## Navigation

| Input | Action |
|---|---|
| **Right-mouse drag** | Orbit (pan in a parallel view) |
| **Shift + right-drag** | Pan |
| **Ctrl + right-drag** | Zoom (drag up to come closer) |
| **Ctrl + Shift + right-drag** | Orbit, even in a parallel view |
| **Alt + right-drag** | Turn to face the nearest axis (see below) |
| **Scroll wheel** | Zoom (anchors on the cursor) |
| ++f1++ / ++f2++ / ++f3++ / ++f4++ | Top / Front / Right / Perspective |
| ++ctrl+e++ / ++ctrl+shift+e++ | Zoom to fit (extents) |
| ++ctrl+w++ | Zoom into a window picked with two corners |
| ++home++ / ++end++ | Undo / redo camera changes, without undoing model edits |
| ++f7++ | Toggle grid |
| ++f8++ | Toggle Ortho (constrain picked points to construction-plane axes) |
| Hold ++shift++ while picking | Ortho while held, or free if Ortho is on: points keep to an axis, and a rectangle's second corner makes a square |
| ++f9++ | Toggle grid snap |

F8 and F9 can change drawing constraints while a command is waiting for a
point; the unfinished drawing continues. Home and End navigate view history
when the command prompt is empty. When editing text, they move the caret.

These are Rhino's chords. Orbit can be moved to the **middle** mouse button
in *Settings → Mouse*; whichever button orbits is the one that takes the
Shift, Ctrl and Alt chords, and the one that swipes.

## Swipe to an axis

Hold ++alt++ and flick the orbit button the way you want to go. The view
turns a quarter of the way round, then settles on whichever axis is nearest,
so a swipe left from Front lands on Right and a swipe down lands on Top. It
is the quickest way to get somewhere in a single maximised pane, where the
alternative is a function key or the View menu.

The swipe turns the camera and nothing else. Do it in a perspective pane and
you get Top *in perspective*, with an ordinary drag to orbit back out of it.
Do it in a pane that is already parallel, such as one of the four in the
default layout, and you land on the whole named view: construction plane,
label and all, exactly as if you had picked it from the menu.

A flick under about 12 pixels is not a swipe, so ++alt++ and a click still
does whatever it did before.

If nothing happens, check whether your desktop uses ++alt++ and a drag to
move windows: some Linux setups do, and the window manager takes the drag
before Serpentine3D sees it. GNOME and current KDE use the Super key for
that, so this is mostly older or hand-configured setups.

## Views turn rather than cut

The swipe, ++f1++ to ++f4++, the View menu and a pane's own title menu all
turn the camera to the new view over about a fifth of a second. Front and
Back look identical on a symmetric model, so a cut tells you nothing about
where you ended up; the motion does. Anything you do next lands it at once,
so two quick presses are two turns rather than a race, and a script that
sets a view and reads it back still sees the answer immediately.

Change the length, or switch it off, in your settings file:

```json
"display": { "view_transition_ms": 180 }
```

Zero cuts straight there, as it did before.

## Mouse chords

A mouse button held with modifiers can run any command. Add one in
*Settings → Shortcuts*, or write it into your settings file:

```json
"mouse": { "chords": { "ctrl+shift+mmb": "zoomselected" } }
```

The chord fires on a **click**, so a drag with the same keys held still
orbits and pans as before. Only the middle and right buttons can be bound —
the left one is busy selecting. Order and spelling don't matter:
`ctrl+shift+mmb`, `mmb+ctrl+shift` and `shift+ctrl+middle` are one binding.
Nothing is bound out of the box.

## Files & editing

| Shortcut | Action |
|---|---|
| ++ctrl+n++ / ++ctrl+o++ / ++ctrl+s++ | New / Open / Save |
| ++ctrl+z++ / ++ctrl+y++ | Undo / Redo |
| ++ctrl+a++ | Select all |
| ++alt+a++ | Keep every region, while CurveBoolean asks which to keep |
| ++ctrl+g++ / ++ctrl+shift+g++ | Group / ungroup |
| ++ctrl+h++ / ++ctrl+shift+h++ | Hide selection / show all hidden objects |
| ++ctrl+l++ / ++ctrl+shift+l++ | Lock selection / unlock all objects |
| ++ctrl+t++ | Trim |
| ++ctrl+j++ | Join |
| ++delete++ / ++backspace++ | Delete selection (the delete key on a Mac is Backspace) |
| ++ctrl+p++ | Export the current sheet to PDF |
| ++ctrl+comma++ | Settings |

The modelling shortcuts are preset on a fresh install and are added when
upgrading older settings. Existing custom bindings take priority. Show all
and Unlock all use the Shift pairs requested for Serpentine3D; Rhino uses
those pairs for choosing individual hidden or locked objects instead.

*Settings → Shortcuts* lists both the modelling presets and the existing
file, editing and view shortcuts. Add, edit or remove a row to change a
binding immediately; removed keys stay unbound after restart. If two rows
use the same key, the conflict is shown and the last valid bindings stay
active until you resolve it. *Restore keyboard defaults* resets keyboard
bindings without changing mouse settings, aliases or object snaps.

## Selection

For Move or Copy, press `V` then Enter to enable **Vertical**. Movement follows
the construction plane's normal through the base point. You can pick a target
or enter a signed distance such as `-25mm`. Add `! _Move _Vertical` or
`! _Copy _Vertical` in *Keyboard Shortcuts* to start with Vertical enabled.

- **Click** to select; **Shift-click** adds, **Ctrl-click** removes; click
  empty space to deselect.
- **Box selection**: drag **left→right** for a *window* (fully enclosed, gold
  box); **right→left** for a *crossing* (anything touched, white box).
- **Objects in the same place** offer themselves: click where two of them
  sit on top of each other and a small list opens, naming each and lighting
  it in the viewport as you point at a row. Nothing a camera angle could
  separate, so the click cannot mean one rather than the other.
- **Something behind something else** is picked in front, as always. To
  reach past it, **hold the button still** for a moment or **Alt-click**:
  the same list, this time of everything under the cursor.
- **Object snaps** — end, mid, center, quadrant, intersection, apparent
  intersection, perpendicular, nearest — toggle on the **osnap bar** under
  the command line. They keep working while a direction is held: the point
  lands on the locked line beside whatever the snap found.
- **AppInt** is the crossing you can see but cannot touch: where a rafter
  passes over a wall in a Top view the two never meet, so **Int** has
  nothing there, and **AppInt** gives you the point anyway, on whichever
  curve is nearer the camera. It belongs to the view you are looking
  through, so it moves when you orbit. Off until you switch it on.
- **Smart guides** line the cursor up with points you have already drawn.
  Rest on a snap for a moment (a gold ring closes round it) and it becomes
  a **tracked point**, a small cross; the cursor then catches on dashed
  guides along the construction plane's X and Y through it, and through
  the last point you picked. Where two guides cross is a snap of its own,
  and so is where a guide meets a curve. A tracked end carries on past
  itself, and resting on an edge offers its direction from the last point
  as *Parallel* and *Perpendicular*. A label by the cursor names what it
  is on. Object snaps always win over a guide. On a sheet they run along
  the page in millimetres, and inside a detail along the plane the detail
  looks at. Tracked points last until
  the command ends, five at most, the oldest going first. The **Guides**
  button on the osnap bar, beside Gumball, turns them off and on, as do
  *Toggle Smart Guides* on the Drafting menu and `smarttrack`;
  **Settings › Object Snaps** holds the rest (the rest time, angle steps
  every 15°, 30° or 45°, and which guides are offered).

## Control points & sub-objects

<figure markdown="span">
  ![The gumball on a selected solid](../assets/img/gumball.png){ width="640" }
  <figcaption>The gumball: arrows move, arcs rotate, knobs scale — and
  ++ctrl+shift++-click a face for push/pull.</figcaption>
</figure>

| Shortcut | Action |
|---|---|
| ++f10++ / ++f11++ | Show / hide control points (curves *and* surfaces) |
| ++ctrl+shift++ + click | Pick a **face** (push/pull) or **edge** (fillet) of a solid |
| ++tab++ | While a command wants a point: lock the direction you're aiming in, then type the distance. ++tab++ again releases it |
| ++ctrl++ + click | While a command wants a point: stand a vertical up from the point you clicked, then type the height (Rhino's elevator mode) |
| Rest on a snap | While a command wants a point: track it, so the cursor lines up with it (smart guides) |
| Tap ++ctrl++ | While a command wants a point: track the spot a click would land on, or let go of the tracked point there. Two quick taps clear them all. On a Mac it is a tap of ++cmd++, and ++alt++ is ++option++ |
| Hold ++alt++ | While a command wants a point: no object snaps and no guides, for a free click |
| Type a number on a guide | Along a tracked point's guide the distance runs from that point (start a line 20 past a corner); along the last point's, it is the leg's length as usual |
| ++ctrl+m++ | Give the viewport you're in the whole window; again puts the layout back. Double-clicking a viewport's title does the same |
| Arrow keys | Nudge the selection along the construction plane (++shift++ ×10, ++ctrl++ ×0.1) |

## Command line

- **Tab** completes command names, except while a command is waiting for a
  point, when it locks the direction instead; **↑ / ↓** recall history.
- **Enter** on an empty line repeats the last command; **Space** is Enter
  too, as in Rhino, so one hand can stay on the mouse (while a command is
  asking for text, such as a layer name, Space is just a space); a
  **right-click** in the viewport is Enter as well — it runs what you've
  typed or repeats the last command. `delete` is never repeated, so a right-click after deleting
  something repeats whatever you were doing before it instead.
- Type command options inline (`cap=n`) or click the chips under the prompt.
- *Help → Command Reference* opens the searchable
  [command reference](commands.md) inside the app. ++f1++ selects Top view.

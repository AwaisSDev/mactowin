"""Icons for the symbol names programs ask the system for ("trash", "arrow.clockwise.circle.fill") and
for AppKit's named templates (NSAddTemplate...).

These are maclayer's own simple drawings, made of a few strokes each on a grid of 24 x 24 (y down); they
stand for the same things as the system's symbols without being copies of them. A name's parts build
on each other: "x.circle" is x in a ring, "x.fill" its solid form, "x.badge.plus" x with a small plus,
"x.slash" x struck out.
"""

from __future__ import annotations

import math
from functools import lru_cache
from typing import Dict, List, Optional, Tuple

# L: a line through points; P: a closed outline; F: a filled polygon; C: a ring (x, y, r); D: a disc;
# A: an arc (x, y, r, from, to in degrees, clockwise from the right); R: a rounded box (x, y, w, h, r);
# B: a filled one. "-" before a letter cuts out instead.
GLYPHS: Dict[str, str] = {
    "plus": "L 12,4 12,20; L 4,12 20,12",
    "minus": "L 4,12 20,12",
    "xmark": "L 5,5 19,19; L 19,5 5,19",
    "checkmark": "L 4,13 10,19 20,5",
    "multiply": "L 6,6 18,18; L 18,6 6,18",
    "info": "D 12,5,1.6; L 9,10 12,10 12,19; L 9,19 15,19",
    "questionmark": "A 12,8,4.5,180,400; L 14.8,11.2 12,14 12,16; D 12,19.5,1.5",
    "exclamationmark": "L 12,4 12,14; D 12,19,1.6",
    "ellipsis": "D 5,12,2; D 12,12,2; D 19,12,2",
    "chevron.left": "L 15,4 8,12 15,20",
    "chevron.right": "L 9,4 16,12 9,20",
    "chevron.up": "L 4,15 12,8 20,15",
    "chevron.down": "L 4,9 12,16 20,9",
    "chevron.up.chevron.down": "L 7,9 12,4 17,9; L 7,15 12,20 17,15",
    "arrow.left": "L 21,12 3,12; L 10,5 3,12 10,19",
    "arrow.right": "L 3,12 21,12; L 14,5 21,12 14,19",
    "arrow.up": "L 12,21 12,3; L 5,10 12,3 19,10",
    "arrow.down": "L 12,3 12,21; L 5,14 12,21 19,14",
    "arrow.up.arrow.down": "L 7,20 7,4; L 3,8 7,4 11,8; L 17,4 17,20; L 13,16 17,20 21,16",
    "arrow.clockwise": "A 12,13,8,-20,290; L 20,3 20,10 13,10",
    "arrow.counterclockwise": "A 12,13,8,-110,200; L 4,3 4,10 11,10",
    "arrow.2.circlepath": "A 12,12,8,-160,-20; A 12,12,8,20,160; L 20,4 20,9.5 14.5,9.5; L 4,20 4,14.5 9.5,14.5",
    "arrow.down.right.and.arrow.up.left": "L 20,20 13,13; L 13,18 13,13 18,13; L 4,4 11,11; L 11,6 11,11 6,11",
    "arrow.up.left.and.arrow.down.right": "L 10,10 4,4; L 4,10 4,4 10,4; L 14,14 20,20; L 20,14 20,20 14,20",
    "arrow.uturn.left": "L 9,4 4,9 9,14; L 4,9 15,9; A 15,14,5,-90,90; L 15,19 9,19",
    "arrow.uturn.right": "L 15,4 20,9 15,14; L 20,9 9,9; A 9,14,5,90,270; L 9,19 15,19",
    "square.and.arrow.up": "L 12,15 12,3; L 8,7 12,3 16,7; L 8,10 5,10 5,21 19,21 19,10 16,10",
    "square.and.arrow.down": "L 12,3 12,15; L 8,11 12,15 16,11; L 8,8 5,8 5,21 19,21 19,8 16,8",
    "square.and.pencil": "L 13,5 4,5 4,20 19,20 19,11; L 10,14 10.6,11.4 19,3 21,5 12.6,13.4 10,14",
    "circle": "C 12,12,9",
    "nosign": "C 12,12,9; L 5.6,5.6 18.4,18.4",
    "circle.fill": "D 12,12,10",
    "square": "R 4,4,16,16,3",
    "square.fill": "B 3,3,18,18,3",
    "triangle": "P 12,4 21,20 3,20",
    "triangle.fill": "F 12,3 22,21 2,21",
    "diamond": "P 12,3 21,12 12,21 3,12",
    "star": "P 12,3 14.7,9.2 21.4,9.8 16.3,14.2 17.8,20.8 12,17.3 6.2,20.8 7.7,14.2 2.6,9.8 9.3,9.2",
    "star.fill": "F 12,2 15,8.8 22.4,9.4 16.8,14.3 18.5,21.6 12,17.7 5.5,21.6 7.2,14.3 1.6,9.4 9,8.8",
    "heart": "A 8,9,4.6,135,340; A 16,9,4.6,200,405; L 4.8,12.3 12,20.5 19.2,12.3",
    "heart.fill": "D 7.6,8.6,5.2; D 16.4,8.6,5.2; F 3.4,11.6 12,21.5 20.6,11.6 12,6",
    "flag": "L 5,21 5,4; P 5,4 19,4 15.5,8.5 19,13 5,13",
    "flag.fill": "L 5,21 5,4; F 5,3 20,3 16.5,8.5 20,14 5,14",
    "bookmark": "P 6,3 18,3 18,21 12,16 6,21",
    "tag": "P 3,3 11,3 21,13 13,21 3,11; C 7.3,7.3,1",
    "pin": "L 9,3 15,3; L 10,3 10,10; L 14,3 14,10; L 10,10 7,14 17,14 14,10; L 12,14 12,21",
    "paperclip": "L 17,8 9.5,15.5; A 8.6,16.4,3.6,45,225; L 6,13.8 14,5.8; A 16,7.6,2.8,220,400",
    "link": "L 9,15 15,9; L 11,7 14,4; A 16.5,7.5,4.2,-135,45; L 19.5,10.5 17,13; L 13,17 10,20; "
            "A 7.5,16.5,4.2,45,225; L 4.5,13.5 7,11",
    "trash": "L 4,6 20,6; L 9,6 9,3.5 15,3.5 15,6; L 6,6 7,21 17,21 18,6; L 10,10 10.3,17.5; L 14,10 13.7,17.5",
    "trash.fill": "L 4,6 20,6; L 9,6 9,3.5 15,3.5 15,6; F 5,7.5 19,7.5 18,22 6,22; -L 10,11 10.3,18; -L 14,11 13.7,18",
    "folder": "P 3,6 9.5,6 11.5,8.5 21,8.5 21,19.5 3,19.5",
    "folder.fill": "F 2,5 10,5 12,7.5 22,7.5 22,20.5 2,20.5",
    "doc": "P 6,3 14,3 19,8 19,21 6,21; L 14,3 14,8 19,8",
    "doc.fill": "F 5,2 14,2 20,8 20,22 5,22; -L 14,2 14,8 20,8",
    "doc.on.doc": "P 9,7 16,7 20,11 20,21 9,21; L 6,17 4,17 4,3 13,3 15,5",
    "doc.text": "P 6,3 14,3 19,8 19,21 6,21; L 9,12 16,12; L 9,16 16,16",
    "note.text": "R 4,4,16,16,2; L 8,9 16,9; L 8,12.5 16,12.5; L 8,16 13,16",
    "tray": "L 3,13 6,5 18,5 21,13; P 3,13 8.5,13 9.5,16 14.5,16 15.5,13 21,13 21,20 3,20",
    "archivebox": "R 3,4,18,5,1; L 5,9 5,20 19,20 19,9; L 10,13 14,13",
    "envelope": "R 3,5,18,14,2; L 4,7 12,13.5 20,7",
    "printer": "L 7,9 7,3 17,3 17,9; R 3,9,18,8,2; R 7,14,10,7,0.5",
    "magnifyingglass": "C 10.5,10.5,6.5; L 15.5,15.5 21,21",
    "gearshape": "GEAR 12,12,9,6.6; C 12,12,3",
    "gearshape.fill": "GEARF 12,12,10.5,7.6; -D 12,12,3.2",
    "slider.horizontal.3": "L 3,6 21,6; D 9,6,2.4; L 3,12 21,12; D 16,12,2.4; L 3,18 21,18; D 7,18,2.4",
    "wrench": "L 6,18 14,10; A 16.5,7.5,4,30,330; C 5.5,18.5,2",
    "hammer": "L 5,20 13,10; P 9,6 13,3 20,10 17,13 14,9.5 12,10.5",
    "wrench.and.screwdriver": "L 5,5 19,19; A 5,5,2.6,60,390; L 19,5 5,19; L 17,3 21,7",
    "paintbrush": "L 20,3 11,12; F 8,12 12,16 9.5,20.5 3,21 5.5,17",
    "pencil": "P 4,20 5,15.5 16,4.5 19.5,8 8.5,19; L 13.6,7 17,10.4",
    "scissors": "C 6,18,2.6; C 18,18,2.6; L 7.5,16 17,3; L 16.5,16 7,3",
    "eye": "L 2.5,12 6,8 12,6 18,8 21.5,12 18,16 12,18 6,16 2.5,12; D 12,12,3",
    "eye.fill": "F 1.5,12 6,7 12,5 18,7 22.5,12 18,17 12,19 6,17; -C 12,12,3.4",
    "lock": "R 5,11,14,10,2; L 8,11 8,8; A 12,8,4,180,360; L 16,8 16,11",
    "lock.fill": "B 4.5,10.5,15,11,2; L 8,11 8,8; A 12,8,4,180,360; L 16,8 16,11",
    "lock.open": "R 5,11,14,10,2; L 8,11 8,7; A 12,7,4,180,350",
    "key": "C 7.5,12,4; L 11.5,12 21,12 21,16; L 17,12 17,15",
    "shield": "P 12,3 20,6 19,14 12,21 5,14 4,6",
    "bell": "L 5,17 19,17 17,14 17,10; A 12,10,5,180,360; L 7,10 7,14 5,17; L 10.5,20.5 13.5,20.5",
    "megaphone": "P 4,10 8,10 19,5 19,19 8,14 4,14; L 8,14 9.5,20 12,20 11,15.5",
    "speaker.wave.2": "F 3,9 7,9 12,5 12,19 7,15 3,15; A 12,12,4.5,-45,45; A 12,12,8.5,-45,45",
    "speaker": "F 5,9 9,9 14,5 14,19 9,15 5,15",
    "mic": "R 9,3,6,11,3; A 12,11,6.5,0,180; L 12,17.5 12,21",
    "play": "P 7,4 19,12 7,20", "play.fill": "F 6,3 21,12 6,21",
    "pause": "L 9,5 9,19; L 15,5 15,19", "pause.fill": "B 6,4,4.5,16,1; B 13.5,4,4.5,16,1",
    "stop": "R 6,6,12,12,1.5", "stop.fill": "B 5,5,14,14,1.5",
    "forward": "P 3,6 11,12 3,18; P 12,6 20,12 12,18", "backward": "P 21,6 13,12 21,18; P 12,6 4,12 12,18",
    "power": "A 12,13,8,-50,230; L 12,3 12,12",
    "clock": "C 12,12,9; L 12,6.5 12,12 16,14.5",
    "stopwatch": "C 12,13.5,7.5; L 12,9.5 12,13.5; L 10,3 14,3; L 12,3 12,6; L 18,6.5 19.5,8",
    "timer": "A 12,12,9,-60,240; L 12,12 7.5,7.5; L 12,3 12,6",
    "calendar": "R 3,5,18,16,2; L 3,10 21,10; L 8,3 8,6; L 16,3 16,6",
    "globe": "C 12,12,9; L 3,12 21,12; L 12,3 8,8 8,16 12,21; L 12,3 16,8 16,16 12,21",
    "network": "C 12,12,9; L 3,12 21,12; L 12,3 8,8 8,16 12,21; L 12,3 16,8 16,16 12,21",
    "safari": "C 12,12,9; F 16.5,7.5 13.2,13.2 7.5,16.5 10.8,10.8",
    "wifi": "A 12,18,13,-130,-50; A 12,18,8,-130,-50; D 12,18,2",
    "antenna.radiowaves.left.and.right": "D 12,12,2; A 12,12,5,-40,40; A 12,12,5,140,220; A 12,12,9,-40,40; "
                                         "A 12,12,9,140,220",
    "house": "L 3,12 12,4 21,12; L 5.5,10 5.5,20 18.5,20 18.5,10; L 10,20 10,14 14,14 14,20",
    "building.2": "R 4,4,9,17,0.5; R 13,10,7,11,0.5; L 7,8 10,8; L 7,12 10,12; L 7,16 10,16",
    "person": "C 12,8,4; A 12,21,8,180,360; L 4,21 20,21",
    "person.fill": "D 12,7.5,4.8; F 3,22 4,17 8,14 16,14 20,17 21,22",
    "person.2": "C 8.5,8.5,3.3; A 8.5,20,6,180,360; L 2.5,20 14.5,20; A 15.8,8.5,3.3,-120,120; L 17,20 21.5,20 20,16 17,14.3",
    "person.crop.circle": "C 12,12,9; C 12,9.5,3; A 12,20,6,200,340",
    "desktopcomputer": "R 3,4,18,12,1.5; L 12,16 12,20; L 8,20 16,20",
    "laptopcomputer": "R 5,5,14,10,1.5; L 2,18.5 22,18.5",
    "keyboard": "R 2,6,20,12,2; L 6,10 6.1,10; L 10,10 10.1,10; L 14,10 14.1,10; L 18,10 18.1,10; L 8,14 16,14",
    "externaldrive": "R 3,8,18,9,2; L 3,13 21,13; D 17.5,15,0.9",
    "battery.100": "R 2,7,18,10,2.5; B 4,9,14,6,1; L 22,10.5 22,13.5",
    "bolt": "P 13,3 5,13.5 11,13.5 10,21 19,10 12.5,10", "bolt.fill": "F 13.5,2 4,14 11,14 9.5,22 20,9.5 12.5,9.5",
    "tortoise": "A 11,15,7,180,360; L 4,15 18,15; A 20,13,2,180,450; L 7,15 7,19; L 15,15 15,19",
    "hare": "L 4,18 18,18; A 11,17,7,190,340; L 16,12 13,4; L 18,12 17,4; C 18.5,14,2",
    "list.bullet": "D 4.5,6,1.5; L 9,6 21,6; D 4.5,12,1.5; L 9,12 21,12; D 4.5,18,1.5; L 9,18 21,18",
    "line.3.horizontal": "L 3,6 21,6; L 3,12 21,12; L 3,18 21,18",
    "line.3.horizontal.decrease": "L 3,6 21,6; L 7,12 17,12; L 10,18 14,18",
    "square.grid.2x2": "R 4,4,6.5,6.5,1; R 13.5,4,6.5,6.5,1; R 4,13.5,6.5,6.5,1; R 13.5,13.5,6.5,6.5,1",
    "square.grid.3x3": "R 3,3,18,18,1; L 9,3 9,21; L 15,3 15,21; L 3,9 21,9; L 3,15 21,15",
    "square.grid.3x3.fill.square": "R 2.5,2.5,19,19,3; B 6,6,3.2,3.2,0; B 10.4,6,3.2,3.2,0; B 14.8,6,3.2,3.2,0; "
                                   "B 6,10.4,3.2,3.2,0; B 10.4,10.4,3.2,3.2,0; B 14.8,10.4,3.2,3.2,0; "
                                   "B 6,14.8,3.2,3.2,0; B 10.4,14.8,3.2,3.2,0; B 14.8,14.8,3.2,3.2,0",
    "sidebar.left": "R 3,5,18,14,2; L 9,5 9,19; L 5.5,9 6.5,9; L 5.5,12 6.5,12",
    "sidebar.right": "R 3,5,18,14,2; L 15,5 15,19; L 17.5,9 18.5,9; L 17.5,12 18.5,12",
    "macwindow": "R 3,4,18,16,2; L 3,9 21,9; D 6,6.5,0.8; D 8.6,6.5,0.8",
    "chart.bar": "R 4,12,4,8,0.5; R 10,7,4,13,0.5; R 16,3.5,4,16.5,0.5",
    "photo": "R 3,5,18,14,2; C 8,10,1.6; L 4,18 10,12.5 13,15 16,12 20.5,16.5",
    "camera": "L 3,8 7,8 9,5 15,5 17,8 21,8 21,19 3,19 3,8; C 12,13,3.5",
    "text.bubble": "P 3,4 21,4 21,16 11,16 7,20.5 7,16 3,16; L 7,8.5 17,8.5; L 7,12 14,12",
    "bubble.left": "P 3,4 21,4 21,16 11,16 7,20.5 7,16 3,16",
    "bubble.left.and.bubble.right": "P 2,3 15,3 15,12 8,12 5,15 5,12 2,12; L 17.5,8 22,8 22,17 19,17 19,20 16,17 10,17 10,14.5",
    "puzzlepiece": "L 4,8 9,8; A 11,6,2.4,130,410; L 13,8 18,8 18,12; A 20,14,2.4,-140,140; L 18,16 18,21 4,21 4,8",
    "bandage": "P 14.5,3 21,9.5 9.5,21 3,14.5; L 9,8.5 15.5,15; L 8.5,9 15,15.5; D 12,12,0.9",
    "hand.thumbsup": "R 3,11,4,9,0.8; L 7,12 11,4; L 11,4 13,5 12.5,10 20,10 18.5,20 7,19",
    "hand.thumbsdown": "R 3,4,4,9,0.8; L 7,12 11,20; L 11,20 13,19 12.5,14 20,14 18.5,4 7,5",
    "face.smiling": "C 12,12,9; D 9,10,1.1; D 15,10,1.1; A 12,12.5,4.5,20,160",
    "textformat": "L 3,19 8.5,5 14,19; L 5,14.5 12,14.5; C 18,15.5,3.2; L 21.2,12.3 21.2,19",
    "bold": "L 7,4 7,20 13,20; A 13,16,4,-90,90; L 7,12 13,12; L 7,4 12,4; A 12,8,4,-90,90",
    "italic": "L 10,4 17,4; L 7,20 14,20; L 14,4 10,20",
    "underline": "L 7,4 7,11; A 12,11,5,0,180; L 17,11 17,4; L 5,20.5 19,20.5",
    "delete.backward": "P 8,5 21,5 21,19 8,19 2.5,12; L 11.5,9 17.5,15; L 17.5,9 11.5,15",
    "app": "R 3,3,18,18,4.5",
    "finder": "R 3,3,18,18,3; L 8,8 8,10.5; L 16,8 16,10.5; A 12,12,6,30,150; L 13,3 10.5,13 13,13 13,21",
    "command": "R 8,8,8,8,0; A 6,6,2.4,90,360; A 18,6,2.4,180,450; A 18,18,2.4,270,540; A 6,18,2.4,0,270",
    "circle.dashed": "A 12,12,9,0,25; A 12,12,9,45,70; A 12,12,9,90,115; A 12,12,9,135,160; A 12,12,9,180,205; "
                     "A 12,12,9,225,250; A 12,12,9,270,295; A 12,12,9,315,340",
    "arrow.2.squarepath": "L 7,9 7,5 18,5 18,14; L 15,11 18,14.5 21,11; L 17,15 17,19 6,19 6,10; L 3,13 6,9.5 9,13",
    "arrow.down.to.line": "L 12,3 12,16; L 6.5,10.5 12,16 17.5,10.5; L 5,20.5 19,20.5",
    "arrow.up.to.line": "L 12,21 12,8; L 6.5,13.5 12,8 17.5,13.5; L 5,3.5 19,3.5",
    "arrow.left.to.line": "L 21,12 8,12; L 13.5,6.5 8,12 13.5,17.5; L 3.5,5 3.5,19",
    "arrow.right.to.line": "L 3,12 16,12; L 10.5,6.5 16,12 10.5,17.5; L 20.5,5 20.5,19",
    "arrow.left.arrow.right": "L 4,7 20,7; L 16,3 20,7 16,11; L 20,17 4,17; L 8,13 4,17 8,21",
    "arrow.left.and.right": "L 3,12 21,12; L 7,8 3,12 7,16; L 17,8 21,12 17,16",
    "arrow.up.and.down": "L 12,3 12,21; L 8,7 12,3 16,7; L 8,17 12,21 16,17",
    "arrow.triangle.branch": "C 6,5,2; C 6,19,2; C 18,7,2; L 6,7 6,17; L 18,9 18,11 15,14 6,14",
    "arrow.triangle.pull": "C 6,5,2; C 6,19,2; C 18,19,2; L 6,7 6,17; L 18,17 18,8 15,5 11,5; L 13.5,2.5 11,5 13.5,7.5",
    "arrow.triangle.merge": "C 6,5,2; C 6,19,2; C 18,12,2; L 6,7 6,17; L 6,7 9,11 16,12",
    "arrow.up.and.down.and.arrow.left.and.right": "L 12,3 12,21; L 3,12 21,12; L 9,6 12,3 15,6; L 9,18 12,21 15,18; L 6,9 3,12 6,15; L 18,9 21,12 18,15",
    "arrow.up.right": "L 5,19 19,5; L 9,5 19,5 19,15",
    "arrow.down.right": "L 5,5 19,19; L 19,9 19,19 9,19",
    "arrow.up.left": "L 19,19 5,5; L 15,5 5,5 5,15",
    "arrow.down.left": "L 19,5 5,19; L 5,9 5,19 15,19",
    "arrow.down.forward.and.arrow.up.backward.rectangle": "R 2.5,4.5,19,15,2.5; L 17.5,16 13.5,12.8; L 13.5,16 13.5,12.8 17,12.8; L 6.5,8 10.5,11.2; L 10.5,8 10.5,11.2 7,11.2",
    "arrowtriangle.right.fill": "F 6,4 20,12 6,20",
    "arrowtriangle.left.fill": "F 18,4 4,12 18,20",
    "arrowtriangle.down.fill": "F 4,6 20,6 12,20",
    "arrowtriangle.up.fill": "F 4,18 20,18 12,4",
    "brain": "A 9,9,4.5,120,330; A 15,9,4.5,210,420; A 8,15,4.5,40,250; A 16,15,4.5,-70,140; L 12,5 12,20",
    "brain.head.profile": "A 11,10,7,120,390; L 17.5,12 19,15 17,15.5 17,18.5 14,18.5 14,21.5; L 7.5,16 7.5,21.5; L 8,9 11,9 11,12; L 14,7 14,10",
    "button.programmable": "C 12,12,9; D 12,12,5.5",
    "viewfinder": "L 3,8 3,3 8,3; L 16,3 21,3 21,8; L 21,16 21,21 16,21; L 8,21 3,21 3,16",
    "ellipsis.viewfinder": "L 3,8 3,3 8,3; L 16,3 21,3 21,8; L 21,16 21,21 16,21; L 8,21 3,21 3,16; D 7.5,12,1.5; D 12,12,1.5; D 16.5,12,1.5",
    "camera.viewfinder": "L 3,8 3,3 8,3; L 16,3 21,3 21,8; L 21,16 21,21 16,21; L 8,21 3,21 3,16; R 6.5,8.5,11,8,1.5; C 12,12.5,2",
    "character.cursor.ibeam": "L 3,18 7,6 11,18; L 4.5,14 9.5,14; L 17,4 17,20; L 15,4 19,4; L 15,20 19,20",
    "cursor": "L 12,4 12,20; L 9,4 15,4; L 9,20 15,20",
    "shield.fill": "F 12,3 20,6 20,12 17,18 12,21.5 7,18 4,12 4,6",
    "checkmark.shield": "P 12,3 20,6 20,12 17,18 12,21.5 7,18 4,12 4,6; L 8.5,11.5 11.3,14.5 15.8,8.5",
    "checkmark.shield.fill": "F 12,3 20,6 20,12 17,18 12,21.5 7,18 4,12 4,6; -L 8.5,11.5 11.3,14.5 15.8,8.5",
    "exclamationmark.shield": "P 12,3 20,6 20,12 17,18 12,21.5 7,18 4,12 4,6; L 12,7.5 12,12.5; D 12,16,1.3",
    "chevron.left.forwardslash.chevron.right": "L 7,6 2,12 7,18; L 17,6 22,12 17,18; L 14,4 10,20",
    "chevron.left.slash.chevron.right": "L 7,6 2,12 7,18; L 17,6 22,12 17,18; L 14,4 10,20",
    "chevron.right.2": "L 5,4 11,12 5,20; L 13,4 19,12 13,20",
    "chevron.left.2": "L 11,4 5,12 11,20; L 19,4 13,12 19,20",
    "circle.lefthalf.filled": "C 12,12,9; F 12,3 8,4 5,6.5 3,12 5,17.5 8,20 12,21",
    "cup.and.saucer": "P 5,6 17,6 16.5,13 14,16 8,16 5.5,13; A 17.5,9.5,2.8,-90,90; L 3,19.5 19,19.5",
    "curlybraces": "L 9,3 7,3.5 6,5 6,10 4,12 6,14 6,19 7,20.5 9,21; L 15,3 17,3.5 18,5 18,10 20,12 18,14 18,19 17,20.5 15,21",
    "cursorarrow": "F 6,3 19,14 13,14.5 16,20.5 13.5,21.5 10.7,15.5 6,19",
    "cursorarrow.click": "F 9,9 20,16 15,17 18,22 15.5,23 13,18 9,21; L 9,2 9,5; L 2,9 5,9; L 4,4 6,6",
    "cursorarrow.rays": "F 9,9 20,16 15,17 18,22 15.5,23 13,18 9,21; L 9,2 9,5; L 2,9 5,9; L 4,4 6,6; L 14,4 12,6; L 4,14 6,12",
    "cursorarrow.motionlines": "F 10,4 21,14 15.5,14.5 18,20 15.5,21 13,15.5 10,19; L 3,8 7,8; L 2,12 7,12; L 3,16 7,16",
    "doc.text.magnifyingglass": "L 11,21 5,21 5,3 13,3 18,8 18,10; L 8,9 12,9; L 8,13 10,13; C 15.5,16,3.6; L 18,18.6 21,21.5",
    "doc.badge.plus": "L 11,21 6,21 6,3 14,3 19,8 19,12; L 14,3 14,8 19,8; L 17,14 17,22; L 13,18 21,18",
    "document.on.document": "P 9,7 16,7 20,11 20,21 9,21; L 6,17 4,17 4,3 13,3 15,5",
    "dot.radiowaves.left.and.right": "D 12,12,2.2; A 12,12,5.5,-45,45; A 12,12,5.5,135,225; A 12,12,9.5,-45,45; A 12,12,9.5,135,225",
    "display": "R 2.5,4,19,13,2; L 12,17 12,20.5; L 8,20.5 16,20.5",
    "display.2": "R 1.5,7,13,9,1.5; L 8,16 8,19; L 5,19 11,19; L 7,4 20.5,4 22.5,6 22.5,13 17,13; L 18,13 18,16",
    "tv": "R 2.5,5,19,13,2; L 8,21 16,21",
    "icloud": "L 6.5,18.5 17.5,18.5; A 17,14.5,4,-80,90; A 11.5,10.5,5.2,185,340; A 6.5,14.5,4,90,265",
    "cloud": "L 6.5,18.5 17.5,18.5; A 17,14.5,4,-80,90; A 11.5,10.5,5.2,185,340; A 6.5,14.5,4,90,265",
    "icloud.and.arrow.up": "L 6.5,17 8,17; L 16,17 17.5,17; A 17,13,4,-80,90; A 11.5,9,5.2,185,340; A 6.5,13,4,90,265; L 12,21.5 12,13; "
                           "L 9,15.5 12,12.5 15,15.5",
    "icloud.and.arrow.down": "L 6.5,17 8,17; L 16,17 17.5,17; A 17,13,4,-80,90; A 11.5,9,5.2,185,340; A 6.5,13,4,90,265; L 12,12.5 12,21; "
                             "L 9,18.5 12,21.5 15,18.5",
    "exclamationmark.icloud": "L 6.5,18.5 17.5,18.5; A 17,14.5,4,-80,90; A 11.5,10.5,5.2,185,340; A 6.5,14.5,4,90,265; L 12,9 12,13; D 12,15.8,1.1",
    "backward.end": "L 5,5 5,19; P 19,5 8,12 19,19",
    "forward.end": "L 19,5 19,19; P 5,5 16,12 5,19",
    "forward.end.fill": "L 19,5 19,19; F 5,4 17,12 5,20",
    "backward.end.fill": "L 5,5 5,19; F 19,4 7,12 19,20",
    "globe.americas": "C 12,12,9.5; F 7,5 13,5 14,8 11,10 10,13 6,10; F 12,13 16,14 15,18 12,20",
    "globe.americas.fill": "D 12,12,10; -F 7,5 13,5 14,8 11,10 10,13 6,10; -F 12,13 16,14 15,18 12,20",
    "ladybug": "C 12,13.5,7; L 12,6.5 12,20.5; L 5,13 2,12; L 19,13 22,12; L 6,18 4,20.5; L 18,18 20,20.5; L 9,7 7.5,4; L 15,7 16.5,4; "
               "D 9,12,1.1; D 15,12,1.1",
    "ant": "D 12,6,2.6; D 12,12,2.4; D 12,18,3.2; L 5,8 10,11; L 19,8 14,11; L 4,14 10,13; L 20,14 14,13; L 6,21 9.5,17; L 18,21 14.5,17",
    "list.bullet.rectangle": "R 2.5,4,19,16,2.5; D 7,9,1.1; D 7,12,1.1; D 7,15,1.1; L 10,9 17,9; L 10,12 17,12; L 10,15 17,15",
    "list.bullet.rectangle.portrait": "R 4.5,2.5,15,19,2.5; D 8,8,1.1; D 8,12,1.1; D 8,16,1.1; L 11,8 16,8; L 11,12 16,12; L 11,16 16,16",
    "list.dash": "L 4,6 6,6; L 4,12 6,12; L 4,18 6,18; L 9,6 20,6; L 9,12 20,12; L 9,18 20,18",
    "list.number": "L 4,4 5,3.5 5,8; L 3.5,11 6,11 3.5,14.5 6,14.5; L 3.5,17 6,17 5,19 6,21 3.5,21; L 10,6 20,6; L 10,12.5 20,12.5; L 10,19 20,19",
    "checklist": "L 3,6 5,8 8,4; L 3,13 5,15 8,11; L 3,19.5 5,21.5 8,17.5; L 11,6 21,6; L 11,13 21,13; L 11,20 21,20",
    "minus.magnifyingglass": "C 10,10,6.5; L 15,15 21,21; L 7,10 13,10",
    "plus.magnifyingglass": "C 10,10,6.5; L 15,15 21,21; L 7,10 13,10; L 10,7 10,13",
    "1.magnifyingglass": "C 10,10,6.5; L 15,15 21,21; L 8.8,8 10.3,7 10.3,13",
    "sparkle": "F 12,2 14,10 22,12 14,14 12,22 10,14 2,12 10,10",
    "sparkles": "F 10,5 11.6,11.4 18,13 11.6,14.6 10,21 8.4,14.6 2,13 8.4,11.4; F 18.5,2 19.3,4.7 22,5.5 19.3,6.3 18.5,9 17.7,6.3 15,5.5 17.7,4.7",
    "sparkle.magnifyingglass": "C 10,10,6.5; L 15,15 21,21; F 10,6 11,9 14,10 11,11 10,14 9,11 6,10 9,9",
    "sparkles.rectangle.stack": "R 3,9,18,12,2; L 5,6 14,6; F 18.5,1.5 19.4,4.6 22.5,5.5 19.4,6.4 18.5,9.5 17.6,6.4 14.5,5.5 17.6,4.6",
    "wand.and.stars": "L 4,20 14,10; L 12,8 16,12; F 18,2 18.9,5.1 22,6 18.9,6.9 18,10 17.1,6.9 14,6 17.1,5.1; D 7,6,1.3; D 19,16,1.3",
    "wand.and.sparkles": "L 4,20 14,10; L 12,8 16,12; F 18,2 18.9,5.1 22,6 18.9,6.9 18,10 17.1,6.9 14,6 17.1,5.1; D 7,6,1.3; D 19,16,1.3",
    "wand.and.rays": "L 4,20 13,11; L 16,8 18,6; L 13,3 13,6; L 21,11 18,11; L 8,6 10,8; L 18,16 16,14",
    "paintbrush.pointed": "L 20,4 11,13; A 8,16,4,-60,180; L 4,16 3,21 8,20",
    "paintpalette": "A 12,12,9,60,350; L 16.5,19.8 14.5,16 17,14 21,14; D 8,9,1.3; D 13,7,1.3; D 7.5,14,1.3; D 17,10,1.3",
    "person.3": "C 12,8,3; A 12,20,6,180,360; C 5,9.5,2.1; L 1.5,17.5 3,14.5 6,14; C 19,9.5,2.1; L 22.5,17.5 21,14.5 18,14",
    "play.rectangle": "R 2.5,5,19,14,2.5; F 10,8.5 16,12 10,15.5",
    "play.rectangle.fill": "B 2,4,20,16,3; -F 10,8 16.5,12 10,16",
    "point.3.connected.trianglepath.dotted": "C 12,5,2.4; C 5,18,2.4; C 19,18,2.4; L 10.6,7.5 6.4,15.5; L 13.4,7.5 17.6,15.5; L 8,18 16,18",
    "point.3.filled.connected.trianglepath.dotted": "D 12,5,2.8; D 5,18,2.8; D 19,18,2.8; L 10.6,7.5 6.4,15.5; L 13.4,7.5 17.6,15.5; L 8,18 16,18",
    "puzzlepiece.extension": "P 4,8 8.5,8 8.5,5 11.5,5 11.5,8 16,8 16,12 19,12 19,15 16,15 16,20 4,20 4,15 7,15 7,12 4,12",
    "questionmark.bubble": "P 3,4 21,4 21,17 12,17 7,21 7,17 3,17; A 12,9,2.4,180,400; L 13.4,10.8 12,12; D 12,14.5,1",
    "bubble.left.and.text.bubble.right": "P 2,3 14,3 14,11 7,11 4,14 4,11 2,11; L 17,8 22,8 22,17 20,17 20,20 17,17 9,17 9,14; L 12,14 18,14",
    "square.dashed": "L 4,8 4,4 8,4; L 16,4 20,4 20,8; L 20,16 20,20 16,20; L 8,20 4,20 4,16; L 11,4 13,4; L 11,20 13,20; L 4,11 4,13; L 20,11 20,13",
    "questionmark.square.dashed": "L 4,8 4,4 8,4; L 16,4 20,4 20,8; L 20,16 20,20 16,20; L 8,20 4,20 4,16; A 12,10,2.5,180,400; L 13.4,12 12,13.5; "
                                  "D 12,16.3,1.1",
    "rectangle": "R 2.5,5,19,14,2.5",
    "rectangle.fill": "B 2,4,20,16,3",
    "rectangle.portrait": "R 5,2.5,14,19,2.5",
    "rectangle.portrait.fill": "B 4,2,16,20,3",
    "rectangle.3.group": "R 2.5,5,9,14,1.5; R 14,5,7.5,6,1.5; R 14,13,7.5,6,1.5",
    "rectangle.3.offgrid": "R 2.5,4,8,6.5,1.5; R 13,8,8.5,6,1.5; R 4,13.5,7.5,6.5,1.5",
    "rectangle.and.hand.point.up.left": "L 9,18 2.5,18 2.5,4 21.5,4 21.5,10; F 10,9 20,15 15.5,16 18,20.5 16,21.5 13.5,17 10,19.5",
    "rectangle.bottomhalf.inset.filled": "R 2.5,5,19,14,2.5; B 5,12,14,4.7,1",
    "rectangle.tophalf.inset.filled": "R 2.5,5,19,14,2.5; B 5,7.3,14,4.7,1",
    "rectangle.lefthalf.inset.filled": "R 2.5,5,19,14,2.5; B 5,7.4,6.5,9.2,1",
    "rectangle.righthalf.inset.filled": "R 2.5,5,19,14,2.5; B 12.5,7.4,6.5,9.2,1",
    "rectangle.inset.filled": "R 2.5,5,19,14,2.5; B 5,7.4,14,9.2,1",
    "rectangle.portrait.inset.filled": "R 5,2.5,14,19,2.5; B 7.4,5,9.2,14,1",
    "rectangle.center.inset.filled": "R 2.5,5,19,14,2.5; B 8,8.5,8,7,1",
    "rectangle.leadinghalf.inset.filled": "R 2.5,5,19,14,2.5; B 5,7.4,6.5,9.2,1",
    "rectangle.trailinghalf.inset.filled": "R 2.5,5,19,14,2.5; B 12.5,7.4,6.5,9.2,1",
    "rectangle.compress.vertical": "L 4,3 20,3; L 4,21 20,21; R 4,10,16,4,1; L 12,5 12,8; L 12,19 12,16",
    "rectangle.expand.vertical": "L 4,3 20,3; L 4,21 20,21; R 4,10,16,4,1; L 9.5,7.5 12,5 14.5,7.5; L 9.5,16.5 12,19 14.5,16.5",
    "rectangle.connected.to.line.below": "R 4,4,16,9,2; L 12,13 12,18; L 3,18.5 21,18.5",
    "rectangle.grid.1x2": "R 3,4,18,7,1.5; R 3,13.5,18,7,1.5",
    "rectangle.grid.2x2": "R 2.5,5,8.5,6.3,1.2; R 13,5,8.5,6.3,1.2; R 2.5,13,8.5,6.3,1.2; R 13,13,8.5,6.3,1.2",
    "rectangle.grid.3x2": "R 2,5,5.6,6,1; R 9.2,5,5.6,6,1; R 16.4,5,5.6,6,1; R 2,13,5.6,6,1; R 9.2,13,5.6,6,1; R 16.4,13,5.6,6,1",
    "rectangle.portrait.and.arrow.right": "L 12,3 5,3 5,21 12,21; L 9,12 21,12; L 17,8 21,12 17,16",
    "rectangle.portrait.and.arrow.forward": "L 12,3 5,3 5,21 12,21; L 9,12 21,12; L 17,8 21,12 17,16",
    "rectangle.portrait.on.rectangle.portrait": "R 8,6,12,16,2; L 5,18 4,17 4,2.5 14,2.5 15,3.5",
    "rectangle.on.rectangle": "R 6.5,8.5,15,11.5,2; L 3.5,15.5 2.5,14.5 2.5,4 17,4 18,5",
    "rectangle.split.2x1": "R 2.5,5,19,14,2.5; L 12,5 12,19",
    "rectangle.split.3x1": "R 2.5,5,19,14,2.5; L 8.8,5 8.8,19; L 15.2,5 15.2,19",
    "rectangle.split.1x2": "R 2.5,5,19,14,2.5; L 2.5,12 21.5,12",
    "rectangle.split.2x2": "R 2.5,5,19,14,2.5; L 2.5,12 21.5,12; L 12,5 12,19",
    "rectangle.stack": "R 3,10,18,11,2; L 5,7 19,7; L 7,4 17,4",
    "rectangle.dashed": "L 3,9 3,5 7,5; L 17,5 21,5 21,9; L 21,15 21,19 17,19; L 7,19 3,19 3,15; L 10.5,5 13.5,5; L 10.5,19 13.5,19",
    "scale.3d": "L 6,18 6,4; L 6,18 20,18; L 6,18 14,10; L 4,6 6,3.5 8,6; L 18,16 20.5,18 18,20; R 14,5,5,5,1",
    "cube": "P 12,3 20,7.5 20,16.5 12,21 4,16.5 4,7.5; L 4,7.5 12,12 20,7.5; L 12,12 12,21",
    "shippingbox": "P 12,3 20,7.5 20,16.5 12,21 4,16.5 4,7.5; L 4,7.5 12,12 20,7.5; L 12,12 12,21; L 8,5.2 16,9.8",
    "shippingbox.fill": "F 12,2 21,7 21,17 12,22 3,17 3,7; -L 4,7.5 12,12 20,7.5; -L 12,12 12,21",
    "sidebar.squares.left": "R 2.5,4.5,19,15,2.5; L 10,4.5 10,19.5; B 4.7,7,3.2,3.2,0.6; B 4.7,12,3.2,3.2,0.6",
    "sidebar.trailing": "R 2.5,4.5,19,15,2.5; L 15.5,4.5 15.5,19.5",
    "sidebar.leading": "R 2.5,4.5,19,15,2.5; L 8.5,4.5 8.5,19.5",
    "square.and.arrow.down.on.square": "R 7,8,14,13,2; L 4,16 3,15 3,5 5,3 8,3; L 14,2 14,15; L 11,12 14,15 17,12",
    "square.on.square": "R 8,8,13,13,2; L 5,16 3,16 3,3 16,3 16,5",
    "square.on.square.dashed": "R 8,8,13,13,2; L 3,8 3,3 8,3; L 12,3 16,3 16,5; L 3,12 3,16 5,16",
    "square.split.1x2": "R 3.5,3.5,17,17,2.5; L 3.5,12 20.5,12",
    "square.split.2x1": "R 3.5,3.5,17,17,2.5; L 12,3.5 12,20.5",
    "square.split.2x2": "R 3.5,3.5,17,17,2.5; L 12,3.5 12,20.5; L 3.5,12 20.5,12",
    "square.stack": "R 4,9,16,12,2.5; L 6,6 18,6; L 8,3 16,3",
    "square.stack.3d.up": "P 12,3 21,7.5 12,12 3,7.5; L 3,12 12,16.5 21,12; L 3,16.5 12,21 21,16.5",
    "squares.leading.rectangle": "B 2,5,4,4,1; B 2,10,4,4,1; B 2,15,4,4,1; R 8.5,5,13,14,2",
    "text.and.command.macwindow": "R 2.5,4,19,16,2.5; L 2.5,8.5 21.5,8.5; L 6,12.5 13,12.5; L 6,16 11,16; C 17,14.5,2",
    "transform.rotation.z": "R 7,7,10,10,1; A 12,12,9.5,200,290; A 12,12,9.5,20,110; L 14,1.5 16,3.5 13.5,5; L 10,22.5 8,20.5 10.5,19",
    "transform.translation.y": "R 7,8,10,8,1; L 12,1.5 12,6; L 10,3.5 12,1.5 14,3.5; L 12,18 12,22.5; L 10,20.5 12,22.5 14,20.5",
    "terminal": "R 2.5,4,19,16,2.5; L 6,8.5 9.5,12 6,15.5; L 11.5,15.5 16,15.5",
    "terminal.fill": "B 2,3.5,20,17,3; -L 6,8.5 9.5,12 6,15.5; -L 11.5,15.5 16,15.5",
    "cpu": "R 6,6,12,12,2; R 9.5,9.5,5,5,0.8; L 9,2.5 9,6; L 15,2.5 15,6; L 9,18 9,21.5; L 15,18 15,21.5; L 2.5,9 6,9; "
           "L 2.5,15 6,15; L 18,9 21.5,9; L 18,15 21.5,15",
    "memorychip": "R 2.5,7,19,9,1.5; L 6,16 6,19; L 10,16 10,19; L 14,16 14,19; L 18,16 18,19; L 6,10 6,13; L 10,10 10,13; L 14,10 14,13; "
                  "L 18,10 18,13",
    "server.rack": "R 3,3.5,18,7,1.5; R 3,13.5,18,7,1.5; D 7,7,1.2; D 7,17,1.2; L 11,7 17,7; L 11,17 17,17",
    "iphone": "R 6.5,2,11,20,2.5; L 10.5,19 13.5,19",
    "ipad": "R 4.5,2,15,20,2.5; L 10,19 14,19",
    "sun.max": "C 12,12,4; L 12,2 12,5; L 12,19 12,22; L 2,12 5,12; L 19,12 22,12; L 5,5 7,7; L 17,17 19,19; L 5,19 7,17; L 17,7 19,5",
    "moon": "A 11,12.5,8.5,30,290; L 14,4.5 12,8 12.5,12 15.5,15.5 18.4,16.8",
    "flame": "P 12,2.5 17,9 19,14 17,19 12,21.5 7,19 5,14 7,10 9,12",
    "lightbulb": "A 12,9.5,6.5,130,410; L 8,14.5 9,18 15,18 16,14.5; L 10,21 14,21",
    "graduationcap": "P 12,5 22,10 12,15 2,10; L 6,12.5 6,17 12,20 18,17 18,12.5; L 22,10 22,16",
    "briefcase": "R 3,8,18,12,2; L 9,8 9,4.5 15,4.5 15,8; L 3,13 21,13",
    "cart": "L 2,4 5,4 8,15 18,15 21,7 6,7; C 9.5,19,1.5; C 16.5,19,1.5",
    "creditcard": "R 2.5,5,19,14,2.5; L 2.5,10 21.5,10; L 6,15 10,15",
    "gift": "R 4,11,16,10,1; R 3,7,18,4,1; L 12,7 12,21; A 9,5,2.2,90,360; A 15,5,2.2,180,450",
    "mappin": "C 12,7,4; L 12,11 12,21",
    "location": "P 21,3 14,21 11.5,12.5 3,10",
    "paperplane": "P 21,3 14.5,21 11,13 3,9.5; L 21,3 11,13",
    "scope": "C 12,12,8; L 12,2 12,7; L 12,17 12,22; L 2,12 7,12; L 17,12 22,12",
    "target": "C 12,12,9.5; C 12,12,5.5; D 12,12,2",
    "waveform": "L 3,10 3,14; L 6.6,7 6.6,17; L 10.2,3.5 10.2,20.5; L 13.8,8 13.8,16; L 17.4,5 17.4,19; L 21,10 21,14",
    "waveform.path.ecg": "L 2,13 7,13 9.5,6 13,19 15.5,11 17,13 22,13",
    "function": "A 13,6,3,180,330; L 10,6 8.5,18; A 5.7,18,3,0,150; L 6,11 14,11; L 14,14 20,20; L 20,14 14,20",
    "number": "L 9,3 7,21; L 17,3 15,21; L 4,9 21,9; L 3,15 20,15",
    "at": "C 12,12,3.5; A 12,12,9,40,360; L 15.5,8.5 15.5,13.5 18,15.5 21,12",
    "signature": "L 3,16 8,6 10,7 7,16 11,11 12,15 15,12 16,15 21,14; L 3,20 21,20",
    "percent": "L 19,4 5,20; C 7,7,3; C 17,17,3",
    "ruler": "R 2,8,20,8,1; L 6,8 6,12; L 10,8 10,11; L 14,8 14,12; L 18,8 18,11",
    "switch.2": "R 2.5,3.5,19,7,3.5; R 2.5,13.5,19,7,3.5; D 6.2,7,2.2; D 17.8,17,2.2",
    "slider.vertical.3": "L 5,3 5,21; L 12,3 12,21; L 19,3 19,21; D 5,8,2.2; D 12,15,2.2; D 19,9,2.2",
    "dial.low": "C 12,12,7; L 12,12 8,16; D 12,2.5,1; D 4,5,1; D 20,5,1",
    "line.3.horizontal.decrease.circle": "C 12,12,9.5; L 7,9 17,9; L 9,12.5 15,12.5; L 10.7,16 13.3,16",
    "line.horizontal.3": "L 4,6 20,6; L 4,12 20,12; L 4,18 20,18",
    "text.alignleft": "L 4,5 20,5; L 4,10 14,10; L 4,15 20,15; L 4,20 14,20",
    "text.aligncenter": "L 4,5 20,5; L 7,10 17,10; L 4,15 20,15; L 7,20 17,20",
    "text.alignright": "L 4,5 20,5; L 10,10 20,10; L 4,15 20,15; L 10,20 20,20",
    "record.circle": "C 12,12,9.5; D 12,12,4.5",
    "repeat": "L 5,11 5,7 19,7; L 16,4 19,7 16,10; L 19,13 19,17 5,17; L 8,14 5,17 8,20",
    "shuffle": "L 3,7 7,7 16,17 21,17; L 3,17 7,17 16,7 21,7; L 18,4 21,7 18,10; L 18,14 21,17 18,20",
    "eject": "P 12,5 20,14 4,14; L 4,18.5 20,18.5",
    "video": "R 2.5,6,13,12,2.5; P 21.5,7.5 21.5,16.5 15.5,12",
    "phone": "P 6,3 9,8 7,10.5 13.5,17 16,15 21,18 18,21.5 9,17 3,8",
    "message": "P 3,4 21,4 21,17 12,17 7,21 7,17 3,17",
    "bell.badge": "L 5,17.5 19,17.5 17.5,15 17.5,10; L 13,4.7 9,5 6.5,8 6.5,15 5,17.5; L 10,20.5 14,20.5; D 18.5,5.5,3",
    "book": "L 12,6 9,4.5 3,4.5 3,18.5 9,18.5 12,20 15,18.5 21,18.5 21,4.5 15,4.5 12,6 12,20",
    "books.vertical": "R 3,4,4,17,0.8; R 8.5,4,4,17,0.8; P 14.5,5.5 18,4.5 21.5,20 18,21",
    "newspaper": "L 18,20 4,20 4,4 18,4 18,20 21,18 21,8 18,8; L 7,8 15,8; L 7,12 15,12; L 7,16 12,16",
}

ALIASES = {
    "gear": "gearshape", "gearshape.2": "gearshape", "gear.circle": "gearshape.circle", "envelope.open": "envelope",
    "document": "doc", "document.fill": "doc.fill", "doc.plaintext": "doc.text", "doc.richtext": "doc.text",
    "arrow.triangle.2.circlepath": "arrow.2.circlepath", "arrow.trianglehead.2.counterclockwise": "arrow.2.circlepath",
    "arrow.trianglehead.2.clockwise": "arrow.2.circlepath", "arrow.trianglehead.clockwise": "arrow.clockwise",
    "arrow.down.forward.and.arrow.up.backward": "arrow.down.right.and.arrow.up.left",
    "arrow.up.backward.and.arrow.down.forward": "arrow.up.left.and.arrow.down.right",
    "arrow.forward": "arrow.right", "arrow.backward": "arrow.left", "chevron.forward": "chevron.right",
    "chevron.backward": "chevron.left", "xmark.bin": "trash", "document.on.trash": "trash",
    "hand.thumbsdown.hand.thumbsup": "hand.thumbsup", "circlebadge": "circle", "circlebadge.fill": "circle.fill",
    "circlebadge.2": "circle", "circlebadge.2.fill": "circle.fill", "network.slash": "globe.slash",
    "pencil.tip.crop.circle": "pencil.circle", "thumbnail.label": "photo", "applescript": "doc.text",
    "applescript.fill": "doc.fill", "slider.horizontal": "slider.horizontal.3", "list.dash": "list.bullet",
    "text.justify": "line.3.horizontal", "text.alignleft": "line.3.horizontal", "display": "desktopcomputer",
    "internaldrive": "externaldrive", "terminal": "macwindow", "speaker.wave.3": "speaker.wave.2",
    "person.2.fill": "person.2", "bookmark.fill": "bookmark", "ellipsis.bubble": "text.bubble",
    "doc.on.clipboard": "doc.on.doc", "clipboard": "doc.on.doc", "square.on.square": "doc.on.doc",
    "folder.circle": "folder", "arrow.forward.folder": "folder.badge.arrow.right",
    "arrow.down.doc": "doc.badge.arrow.down", "arrow.up.doc": "doc.badge.arrow.up", "lock.shield": "shield",
}

# AppKit's named images: (symbol, whether it is a template, colour)
NAMED = {
    "NSAddTemplate": "plus", "NSRemoveTemplate": "minus", "NSActionTemplate": "gearshape.fill",
    "NSRefreshTemplate": "arrow.clockwise", "NSRefreshFreestandingTemplate": "arrow.clockwise.circle.fill",
    "NSStopProgressTemplate": "xmark", "NSStopProgressFreestandingTemplate": "xmark.circle.fill",
    "NSGoLeftTemplate": "chevron.left", "NSGoRightTemplate": "chevron.right", "NSGoBackTemplate": "chevron.left",
    "NSGoForwardTemplate": "chevron.right", "NSLeftFacingTriangleTemplate": "chevron.left",
    "NSRightFacingTriangleTemplate": "chevron.right", "NSMenuOnStateTemplate": "checkmark",
    "NSMenuCheckmark": "checkmark", "NSMenuMixedState": "minus", "NSMenuMixedStateTemplate": "minus",
    "NSShareTemplate": "square.and.arrow.up", "NSLockLockedTemplate": "lock.fill", "NSLockUnlockedTemplate": "lock.open",
    "NSFollowLinkFreestandingTemplate": "arrow.right.circle.fill", "NSRevealFreestandingTemplate":
    "magnifyingglass.circle.fill", "NSInvalidDataFreestandingTemplate": "exclamationmark.triangle.fill",
    "NSQuickLookTemplate": "eye.fill", "NSBookmarksTemplate": "bookmark", "NSSmartBadgeTemplate": "gearshape.fill",
    "NSTouchBarAddTemplate": "plus", "NSListViewTemplate": "line.3.horizontal", "NSIconViewTemplate": "square.grid.2x2",
    "NSColumnViewTemplate": "sidebar.left", "NSFlowViewTemplate": "photo", "NSPathTemplate": "folder",
    "NSEnterFullScreenTemplate": "arrow.up.left.and.arrow.down.right",
    "NSExitFullScreenTemplate": "arrow.down.right.and.arrow.up.left", "NSHomeTemplate": "house",
    "NSBluetoothTemplate": "antenna.radiowaves.left.and.right", "NSCaution": "exclamationmark.triangle.fill",
    "NSInfo": "info.circle.fill", "NSFolder": "folder.fill", "NSUser": "person.fill", "NSUserGuest": "person.fill",
    "NSUserGroup": "person.2", "NSEveryone": "person.2", "NSUserAccounts": "person.2", "NSNetwork": "globe",
    "NSAdvanced": "gearshape.fill", "NSPreferencesGeneral": "slider.horizontal.3", "NSComputer": "desktopcomputer",
    "NSTrashEmpty": "trash", "NSTrashFull": "trash.fill", "NSStatusAvailable": "circle.fill",
    "NSStatusPartiallyAvailable": "circle.fill", "NSStatusUnavailable": "circle.fill", "NSStatusNone": "circle",
    "NSColorPanel": "paintbrush", "NSFontPanel": "textformat", "NSMultipleDocuments": "doc.on.doc",
    "NSBonjour": "antenna.radiowaves.left.and.right", "NSMobileMe": "globe", "NSDotMac": "globe",
    # (made for the Touch Bar, but some programs have them on their buttons)
    "NSTouchBarAddDetailTemplate": "plus.circle", "NSTouchBarAudioInputTemplate": "mic",
    "NSTouchBarAudioInputMuteTemplate": "mic.slash", "NSTouchBarAudioOutputMuteTemplate": "speaker.slash",
    "NSTouchBarAudioOutputVolumeHighTemplate": "speaker.wave.3", "NSTouchBarAudioOutputVolumeMediumTemplate": "speaker.wave.2",
    "NSTouchBarAudioOutputVolumeOffTemplate": "speaker", "NSTouchBarBookmarksTemplate": "book",
    "NSTouchBarColorPickerFillTemplate": "paintbrush.fill", "NSTouchBarColorPickerFontTemplate": "textformat",
    "NSTouchBarColorPickerStrokeTemplate": "paintbrush", "NSTouchBarCommunicationTemplate": "bubble.left",
    "NSTouchBarCommunicationVideoTemplate": "video", "NSTouchBarComposeTemplate": "square.and.pencil",
    "NSTouchBarCopyTemplate": "doc.on.doc", "NSTouchBarDeleteTemplate": "trash",
    "NSTouchBarDownloadTemplate": "arrow.down.circle",
    "NSTouchBarEnterFullScreenTemplate": "arrow.up.left.and.arrow.down.right",
    "NSTouchBarExitFullScreenTemplate": "arrow.down.right.and.arrow.up.left", "NSTouchBarFastForwardTemplate": "forward.fill",
    "NSTouchBarFolderTemplate": "folder", "NSTouchBarFolderCopyToTemplate": "folder",
    "NSTouchBarFolderMoveToTemplate": "folder", "NSTouchBarGetInfoTemplate": "info.circle",
    "NSTouchBarGoBackTemplate": "chevron.left", "NSTouchBarGoDownTemplate": "chevron.down",
    "NSTouchBarGoForwardTemplate": "chevron.right", "NSTouchBarGoUpTemplate": "chevron.up",
    "NSTouchBarHistoryTemplate": "clock", "NSTouchBarIconViewTemplate": "square.grid.2x2",
    "NSTouchBarListViewTemplate": "list.bullet", "NSTouchBarNewFolderTemplate": "folder.badge.plus",
    "NSTouchBarNewMessageTemplate": "square.and.pencil", "NSTouchBarOpenInBrowserTemplate": "safari",
    "NSTouchBarPauseTemplate": "pause.fill", "NSTouchBarPlayTemplate": "play.fill", "NSTouchBarQuickLookTemplate": "eye",
    "NSTouchBarRecordTemplate": "record.circle", "NSTouchBarRecordStopTemplate": "stop.fill",
    "NSTouchBarRefreshTemplate": "arrow.clockwise", "NSTouchBarRemoveTemplate": "minus",
    "NSTouchBarRewindTemplate": "backward.fill", "NSTouchBarSearchTemplate": "magnifyingglass",
    "NSTouchBarShareTemplate": "square.and.arrow.up", "NSTouchBarSidebarTemplate": "sidebar.left",
    "NSTouchBarSkipAheadTemplate": "forward.end.fill", "NSTouchBarSkipToEndTemplate": "forward.end.fill",
    "NSTouchBarSkipToStartTemplate": "backward.end.fill", "NSTouchBarSlideshowTemplate": "play.rectangle",
    "NSTouchBarTagIconTemplate": "tag", "NSTouchBarTextBoldTemplate": "bold",
    "NSTouchBarTextCenterAlignTemplate": "text.aligncenter", "NSTouchBarTextItalicTemplate": "italic",
    "NSTouchBarTextJustifiedAlignTemplate": "text.justify", "NSTouchBarTextLeftAlignTemplate": "text.alignleft",
    "NSTouchBarTextListTemplate": "list.bullet", "NSTouchBarTextRightAlignTemplate": "text.alignright",
    "NSTouchBarTextUnderlineTemplate": "underline", "NSTouchBarUserTemplate": "person",
    "NSTouchBarUserAddTemplate": "person.badge.plus", "NSTouchBarUserGroupTemplate": "person.2",
}
COLORS = {"NSCaution": (0.98, 0.75, 0.1), "NSInfo": (0.1, 0.48, 1.0), "NSFolder": (0.36, 0.7, 0.95),
          "NSStatusAvailable": (0.2, 0.78, 0.35), "NSStatusPartiallyAvailable": (1.0, 0.75, 0.1),
          "NSStatusUnavailable": (0.95, 0.25, 0.2), "NSStatusNone": (0.6, 0.6, 0.6), "NSNetwork": (0.2, 0.45, 0.85),
          "NSAdvanced": (0.45, 0.45, 0.48), "NSPreferencesGeneral": (0.4, 0.4, 0.44), "NSUser": (0.45, 0.5, 0.6),
          "NSUserGuest": (0.6, 0.6, 0.65), "NSEveryone": (0.45, 0.5, 0.6), "NSUserGroup": (0.45, 0.5, 0.6),
          "NSUserAccounts": (0.45, 0.5, 0.6), "NSComputer": (0.4, 0.4, 0.44), "NSTrashEmpty": (0.5, 0.5, 0.55),
          "NSTrashFull": (0.5, 0.5, 0.55), "NSColorPanel": (0.8, 0.35, 0.6), "NSFontPanel": (0.3, 0.3, 0.35),
          "NSMultipleDocuments": (0.5, 0.5, 0.55)}
WIDTH = 1.9                                               # a stroke's, on the grid

Shape = Tuple[bool, list]                                 # (cuts out, polygons filled where they wind)


# ======================================================================= from names to shapes

def _arc(x, y, r, a, b) -> list:
    n = max(6, int(abs(b - a) / 9))
    return [(x + r * math.cos(math.radians(a + (b - a) * i / n)), y + r * math.sin(math.radians(a + (b - a) * i / n)))
            for i in range(n + 1)]


def _box(x, y, w, h, r) -> list:
    if r <= 0:
        return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
    return _arc(x + w - r, y + r, r, -90, 0) + _arc(x + w - r, y + h - r, r, 0, 90) + \
        _arc(x + r, y + h - r, r, 90, 180) + _arc(x + r, y + r, r, 180, 270)


def _gear(x, y, outer, inner) -> list:
    out = []
    for i in range(8):
        a = math.radians(45 * i)
        for da, r in ((-0.27, inner), (-0.17, outer), (0.17, outer), (0.27, inner)):
            out.append((x + r * math.cos(a + da), y + r * math.sin(a + da)))
    return out


def _parse(text: str, width: float) -> List[Shape]:
    from .graphics import outline

    shapes: List[Shape] = []
    for part in text.split(";"):
        words = part.split()
        if not words:
            continue
        cut, kind = words[0].startswith("-"), words[0].lstrip("-")
        numbers = [float(n) for w in words[1:] for n in w.split(",") if n and n != "A"]
        points = list(zip(numbers[::2], numbers[1::2]))
        if kind in ("C", "D"):
            points = _arc(*numbers, 0, 360)[:-1]
        elif kind == "A":
            points = _arc(*numbers)
        elif kind in ("R", "B"):
            points = _box(*numbers)
        elif kind.startswith("GEAR"):
            points = _gear(*numbers)
        if kind in ("F", "D", "B", "GEARF"):
            shapes.append((cut, [points]))
        else:
            shapes.append((cut, outline([(points, kind not in ("L", "A"))], width + (0.8 if cut else 0.0), 1, 1, 10.0)))
    return shapes


def _scaled(shapes: List[Shape], k: float, dx: float, dy: float, cut: bool = False) -> List[Shape]:
    return [(c != cut, [[(x * k + dx, y * k + dy) for x, y in p] for p in polys]) for c, polys in shapes]


def known(name: str) -> bool:
    return shapes_of(name) is not None


@lru_cache(maxsize=512)
def shapes_of(name: str) -> Optional[tuple]:
    """What to paint for a symbol, in order; None for a name with no drawing here."""
    name = ALIASES.get(name, name)
    if name in GLYPHS:
        return tuple(_parse(GLYPHS[name], WIDTH))
    if name.endswith(".badge"):                           # just a dot in the corner
        inner = shapes_of(name[:-len(".badge")])
        return None if inner is None else inner + tuple(_parse("D 19,5,3.4", WIDTH))
    base, _, badge = name.partition(".badge.")
    if badge:
        body, mark = shapes_of(base), shapes_of(badge) or shapes_of(badge.partition(".")[0])
        if body is None:
            return None
        disc = [(True, [_arc(18, 18, 7.4, 0, 360)[:-1]])]
        return tuple(_scaled(list(body), 0.88, 0, 0) + (disc + _scaled(list(mark), 0.46, 12.5, 12.5) if mark else []))
    for end, ring in ((".circle.fill", "D 12,12,11"), (".square.fill", "B 2,2,20,20,4.5"),
                      (".triangle.fill", "F 12,1.5 23,21.5 1,21.5"), (".circle", "C 12,12,10"),
                      (".square", "R 3,3,18,18,4"), (".triangle", "P 12,3 21.5,20.5 2.5,20.5")):
        if name.endswith(end):
            inner = shapes_of(name[:-len(end)])
            if inner is None:
                return None
            k, dy = (0.42, 9.0) if "triangle" in end else (0.56, 12 - 12 * 0.56)
            return tuple(_parse(ring, 1.7) + _scaled(list(inner), k, 12 - 12 * k, dy, cut=end.endswith("fill")))
    if name.endswith(".circle.dotted"):
        inner = shapes_of(name[:-len(".circle.dotted")])
        return tuple(_parse(GLYPHS["circle.dashed"], 1.7) + _scaled(list(inner), 0.56, 5.28, 5.28)) if inner else None
    if name.endswith(".slash"):
        inner = shapes_of(name[:-len(".slash")])
        return None if inner is None else inner + tuple(_parse("-L 5,2.5 21.5,19; L 3.5,3.5 20.5,20.5", WIDTH))
    if name.endswith(".fill"):                            # no solid form of its own: the outline, filled in
        inner = shapes_of(name[:-len(".fill")])
        return inner
    return None


# ======================================================================= pixels

def _coverage(polygons: list, n: int) -> List[float]:
    """How much of each pixel of an n x n picture of the grid some polygons cover (nonzero winding)."""
    k, fine = n / 24.0, 4
    out = [0.0] * (n * n)
    edges = []
    for p in polygons:
        for (x0, y0), (x1, y1) in zip(p, p[1:] + p[:1]):
            if y0 != y1:
                edges.append((x0 * k, y0 * k, x1 * k, y1 * k))
    for row in range(n * fine):
        y = (row + 0.5) / fine
        hits = sorted((x0 + (y - y0) * (x1 - x0) / (y1 - y0), 1 if y1 > y0 else -1) for x0, y0, x1, y1 in edges
                      if min(y0, y1) <= y < max(y0, y1))
        wind, start, base = 0, 0.0, row // fine * n
        for x, d in hits:
            if wind == 0:
                start = x
            wind += d
            if wind == 0:
                a, b = max(0.0, start), min(float(n), x)
                i = int(a)
                while i < b and i < n:
                    out[base + i] += (min(b, i + 1) - max(a, i)) / fine
                    i += 1
    return out


@lru_cache(maxsize=256)
def picture(name: str, n: int, color: Tuple[float, float, float] = (0.0, 0.0, 0.0)) -> Optional[bytes]:
    """A symbol as n x n pixels, RGBA."""
    shapes = shapes_of(name)
    if shapes is None:
        shapes = tuple(_parse(GLYPHS["circle.dashed"], WIDTH))        # something is there, though not what
    alpha = [0.0] * (n * n)
    for cut, polygons in shapes:
        for i, c in enumerate(_coverage(polygons, n)):
            if c > 0:
                c = min(1.0, c)
                alpha[i] = alpha[i] * (1 - c) if cut else alpha[i] + c - alpha[i] * c
    rgb = bytes(int(round(255 * c)) for c in color)
    return b"".join(rgb + bytes((int(round(255 * a)),)) for a in alpha)

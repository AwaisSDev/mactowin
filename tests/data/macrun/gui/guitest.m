// GUI tests: guitest <name> puts up a window; the GUI script of the test drives it and the output says
// what the program saw.
#include "guitest.h"
extern Class objc_getClass(const char *);

static NSWindow *win;
static NSView *root;

static NSTextField *field(CGFloat y, NSString *text, id delegate) {
    NSTextField *f = [[NSTextField alloc] initWithFrame:NSMakeRect(20, y, 200, 22)];
    f.stringValue = text;
    f.delegate = delegate;
    [root addSubview:f];
    return f;
}

// ---------------------------------------------------------------- fields: editing, focus, keys, bindings
@interface Model : NSObject
@property (copy) NSString *name;
@property (strong) NSNumber *on;
@end
@implementation Model @end

@interface Fields : NSObject <NSApplicationDelegate>
@property (strong) NSTextField *one, *two, *three;
@property (strong) Model *model;
@end
@implementation Fields
- (void)start {
    self.one = field(200, @"first", self);
    self.two = field(170, @"second", self);
    self.three = field(140, @"", nil);
    self.two.target = self;
    self.two.action = @selector(entered:);
    self.model = [Model new];
    self.model.name = @"bound";
    self.model.on = [NSNumber numberWithBool:YES];
    [self.three bind:@"value" toObject:self.model withKeyPath:@"name" options:nil];
    NSButton *check = [NSButton checkboxWithTitle:@"On" target:nil action:0];
    check.frame = NSMakeRect(20, 110, 100, 18);
    [root addSubview:check];
    [check bind:@"value" toObject:self.model withKeyPath:@"on" options:nil];
    NSButton *ok = [NSButton buttonWithTitle:@"OK" target:self action:@selector(ok:)];
    ok.frame = NSMakeRect(20, 60, 100, 32);
    ok.keyEquivalent = @"\r";
    [root addSubview:ok];
    say(@"bound %@ state %ld", self.three.stringValue, check.state);
    [win makeFirstResponder:self.one];
    NSText *editor = (NSText *)[win firstResponder];
    say(@"editor %d is text %d delegate chain %d selected %lu+%lu", editor == [self.one currentEditor],
        [editor isKindOfClass:[NSText class]], [editor nextResponder] == self.one, editor.selectedRange.location,
        editor.selectedRange.length);
}
- (void)controlTextDidBeginEditing:(NSNotification *)n { say(@"begin %@", [[n object] stringValue]); }
- (void)controlTextDidChange:(NSNotification *)n { say(@"change %@", [[n object] stringValue]); }
- (void)controlTextDidEndEditing:(NSNotification *)n {
    say(@"end %@ movement %ld", [[n object] stringValue],
        [[[n userInfo] objectForKey:@"NSTextMovement"] integerValue]);
}
- (BOOL)control:(NSControl *)c textView:(NSText *)t doCommandBySelector:(SEL)s {
    if (s == @selector(moveUp:)) {
        say(@"up in %@ at %lu", t.string, t.selectedRange.location);
        t.string = @"history";
        return YES;
    }
    return NO;
}
- (void)moveUp:(id)s {}
- (void)entered:(NSControl *)s { say(@"entered %@", s.stringValue); }
- (void)ok:(id)s { say(@"ok, model %@ %@", self.model.name, self.model.on); }
- (void)about:(id)s { say(@"about"); }
@end

// ---------------------------------------------------------------- mouse: events in a program's own view
@interface Pad : NSView @end
@implementation Pad
- (BOOL)acceptsFirstResponder { return YES; }
- (BOOL)isFlipped { return YES; }
- (void)drawRect:(NSRect)r { [[NSColor whiteColor] set]; NSRectFill(self.bounds); }
- (NSPoint)at:(NSEvent *)e { return [self convertPoint:e.locationInWindow fromView:nil]; }
- (void)mouseDown:(NSEvent *)e {
    NSPoint p = [self at:e];
    say(@"down %g,%g clicks %ld", p.x, p.y, e.clickCount);
}
- (void)mouseDragged:(NSEvent *)e { NSPoint p = [self at:e]; say(@"drag %g,%g", p.x, p.y); }
- (void)mouseUp:(NSEvent *)e { NSPoint p = [self at:e]; say(@"up %g,%g", p.x, p.y); }
- (void)scrollWheel:(NSEvent *)e { say(@"wheel"); }
- (void)keyDown:(NSEvent *)e {
    say(@"key %@ code %d shift %d", e.characters, e.keyCode, (e.modifierFlags & NSShiftKeyMask) != 0);
}
@end
@interface Mouse : NSObject <NSApplicationDelegate> @end
@implementation Mouse
- (void)start { [root addSubview:[[Pad alloc] initWithFrame:NSMakeRect(50, 50, 200, 100)]]; }
- (void)about:(id)s { say(@"about"); }
@end

// ---------------------------------------------------------------- scroll: a document larger than its scroll view
@interface Big : NSView @end
@implementation Big
- (BOOL)isFlipped { return YES; }
- (void)drawRect:(NSRect)r {
    for (int i = 0; i < 20; i++) {
        [[NSColor colorWithCalibratedRed:i / 20.0 green:0.6 blue:1 - i / 20.0 alpha:1] set];
        NSRectFill(NSMakeRect(0, i * 50, 600, 48));
    }
}
- (void)mouseDown:(NSEvent *)e {
    NSPoint p = [self convertPoint:e.locationInWindow fromView:nil];
    say(@"hit %g,%g", p.x, p.y);
}
@end
@interface Scroll : NSObject <NSApplicationDelegate>
@property (strong) NSScrollView *scroll;
@end
@implementation Scroll
- (void)start {
    NSScrollView *s = self.scroll = [[NSScrollView alloc] initWithFrame:NSMakeRect(20, 20, 300, 200)];
    s.hasVerticalScroller = s.hasHorizontalScroller = YES;
    s.borderType = 2;
    s.documentView = [[Big alloc] initWithFrame:NSMakeRect(0, 0, 600, 1000)];
    s.autoresizingMask = 18;
    [root addSubview:s];
    NSSize c = s.contentSize;
    say(@"content %gx%g knob %.3f", c.width, c.height, s.verticalScroller.knobProportion);
    [[NSNotificationCenter defaultCenter] addObserver:self selector:@selector(moved:)
                                                 name:@"NSViewBoundsDidChangeNotification" object:s.contentView];
    [s.documentView scrollRectToVisible:NSMakeRect(0, 500, 10, 50)];
    [s.documentView scrollPoint:NSMakePoint(40, 5000)];
    [s.documentView scrollPoint:NSMakePoint(0, 0)];
}
- (void)moved:(NSNotification *)n {
    NSRect r = self.scroll.documentVisibleRect;
    say(@"at %g,%g %gx%g bar %.2f", r.origin.x, r.origin.y, r.size.width, r.size.height,
        self.scroll.verticalScroller.doubleValue);
}
@end

// ---------------------------------------------------------------- table: view-based, sorting, selection, reuse
static NSTableColumn *column(NSString *name, CGFloat width) {
    NSTableColumn *c = [[NSTableColumn alloc] initWithIdentifier:name];
    c.title = name;
    c.width = width;
    return c;
}
static NSScrollView *scrolled(NSView *document) {
    NSScrollView *s = [[NSScrollView alloc] initWithFrame:NSMakeRect(20, 20, 360, 240)];
    s.hasVerticalScroller = YES;
    s.borderType = 2;
    s.documentView = document;
    [root addSubview:s];
    return s;
}
@interface Person : NSObject
@property (copy) NSString *name;
@property NSInteger age;
@end
@implementation Person @end

@interface Table : NSObject <NSApplicationDelegate>
@property (strong) NSTableView *table;
@property (strong) NSMutableArray *people;
@property int made;
@end
@implementation Table
- (void)start {
    self.people = [NSMutableArray arrayWithArray:@[]];
    for (int i = 0; i < 100; i++) {
        Person *p = [Person new];
        p.name = [NSString stringWithFormat:@"Person %02d", i];
        p.age = (i * 37) % 100;
        [self.people addObject:p];
    }
    NSTableView *t = self.table = [[NSTableView alloc] initWithFrame:NSMakeRect(0, 0, 340, 200)];
    [t addTableColumn:column(@"name", 200)];
    [t addTableColumn:column(@"age", 80)];
    for (int i = 0; i < 2; i++) {
        NSTableColumn *c = [t valueForKey:@"tableColumns"][i];
        c.sortDescriptorPrototype = [NSSortDescriptor sortDescriptorWithKey:c.identifier ascending:YES];
    }
    t.rowHeight = 20;
    t.allowsMultipleSelection = YES;
    t.usesAlternatingRowBackgroundColors = YES;
    t.dataSource = self;
    t.delegate = self;
    t.target = self;
    t.doubleAction = @selector(opened:);
    scrolled(t);
    [win makeFirstResponder:t];
}
- (NSInteger)numberOfRowsInTableView:(NSTableView *)t { return [self.people count]; }
- (NSView *)tableView:(NSTableView *)t viewForTableColumn:(NSTableColumn *)c row:(NSInteger)row {
    NSTableCellView *cell = (NSTableCellView *)[t makeViewWithIdentifier:c.identifier owner:self];
    if (!cell) {
        self.made++;
        cell = [[NSTableCellView alloc] initWithFrame:NSMakeRect(0, 0, 100, 20)];
        cell.identifier = c.identifier;
        NSTextField *f = [NSTextField labelWithString:@""];
        f.frame = NSMakeRect(2, 2, 96, 16);
        f.autoresizingMask = 2;
        cell.textField = f;
        [cell addSubview:f];
    }
    cell.textField.stringValue = [NSString stringWithFormat:@"%@", [self.people[row] valueForKey:c.identifier]];
    return cell;
}
- (BOOL)tableView:(NSTableView *)t shouldSelectRow:(NSInteger)row { return row != 3; }
- (void)tableViewSelectionDidChange:(NSNotification *)n {
    NSIndexSet *s = self.table.selectedRowIndexes;
    if ([s count]) say(@"selected %lu: %lu-%lu", [s count], [s firstIndex], [s lastIndex]);
    else say(@"selected none");
}
- (void)tableView:(NSTableView *)t sortDescriptorsDidChange:(NSArray *)old {
    NSSortDescriptor *d = t.sortDescriptors[0];
    [self.people sortUsingDescriptors:t.sortDescriptors];
    [t reloadData];
    say(@"sort %@ %d first %@ of %lu", d.key, d.ascending, [self.people[0] name], [t.sortDescriptors count]);
}
- (void)opened:(NSTableView *)t { say(@"open %@ column %ld", [self.people[t.clickedRow] name], t.clickedColumn); }
- (void)about:(id)s {
    NSRange r = [self.table rowsInRect:self.table.visibleRect];
    say(@"rows %lu+%lu, few cells made: %d", r.location, r.length, self.made < 60);
}
@end

// ---------------------------------------------------------------- cells: cell-based, checkboxes, editing
@interface Bar : NSTextFieldCell @end
@implementation Bar
- (void)drawInteriorWithFrame:(NSRect)f inView:(NSView *)v {
    [[NSColor colorWithCalibratedRed:0.4 green:0.8 blue:0.4 alpha:1] set];
    NSRectFill(NSMakeRect(f.origin.x, f.origin.y + 2, f.size.width * [self.objectValue integerValue] / 10,
                          f.size.height - 4));
    [super drawInteriorWithFrame:f inView:v];
}
@end
@interface Cells : NSObject <NSApplicationDelegate>
@property (strong) NSTableView *table;
@property (strong) NSMutableArray *names, *flags;
@end
@implementation Cells
- (void)start {
    self.names = [NSMutableArray arrayWithArray:@[@"alpha", @"beta", @"a name far too long for its column"]];
    self.flags = [NSMutableArray arrayWithArray:@[@1, @0, @0]];
    NSTableView *t = self.table = [[NSTableView alloc] initWithFrame:NSMakeRect(0, 0, 340, 200)];
    NSTableColumn *on = column(@"on", 30), *name = column(@"name", 150), *bar = column(@"bar", 100);
    NSButtonCell *check = [NSButtonCell new];
    [check setButtonType:3];
    check.title = @"";
    on.dataCell = check;
    bar.dataCell = [Bar new];
    [t addTableColumn:on];
    [t addTableColumn:name];
    [t addTableColumn:bar];
    t.dataSource = self;
    t.delegate = self;
    scrolled(t);
}
- (NSInteger)numberOfRowsInTableView:(NSTableView *)t { return [self.names count]; }
- (id)tableView:(NSTableView *)t objectValueForTableColumn:(NSTableColumn *)c row:(NSInteger)row {
    if ([c.identifier isEqual:@"on"]) return self.flags[row];
    if ([c.identifier isEqual:@"bar"]) return [NSNumber numberWithInteger:3 + row * 3];
    return self.names[row];
}
- (void)tableView:(NSTableView *)t setObjectValue:(id)v forTableColumn:(NSTableColumn *)c row:(NSInteger)row {
    say(@"set %@ %ld to %@", c.identifier, row, v);
    if ([c.identifier isEqual:@"on"]) self.flags[row] = v;
    else self.names[row] = v;
}
- (void)tableViewSelectionDidChange:(NSNotification *)n { say(@"selected %ld", self.table.selectedRow); }
@end

// ---------------------------------------------------------------- outline: items that expand
@interface Node : NSObject
@property (copy) NSString *name;
@property (strong) NSArray *children;
@end
@implementation Node @end
static Node *node(NSString *name, NSArray *children) {
    Node *n = [Node new];
    n.name = name;
    n.children = children;
    return n;
}
@interface Outline : NSObject <NSApplicationDelegate>
@property (strong) NSOutlineView *outline;
@property (strong) Node *top;
@end
@implementation Outline
- (void)start {
    self.top = node(@"top", @[node(@"fruit", @[node(@"apple", nil), node(@"berry", @[node(@"blue", nil),
        node(@"straw", nil)])]), node(@"stone", nil), node(@"tree", @[node(@"oak", nil)])]);
    NSOutlineView *o = self.outline = [[NSOutlineView alloc] initWithFrame:NSMakeRect(0, 0, 340, 200)];
    NSTableColumn *c = column(@"name", 300);
    [o addTableColumn:c];
    o.outlineTableColumn = c;
    o.headerView = nil;
    o.dataSource = self;
    o.delegate = self;
    scrolled(o);
    [o expandItem:self.top.children[0]];
    [win makeFirstResponder:o];
    say(@"rows %ld level %ld", o.numberOfRows, [o levelForRow:1]);
}
- (NSArray *)under:(Node *)n { return n ? n.children : self.top.children; }
- (NSInteger)outlineView:(NSOutlineView *)o numberOfChildrenOfItem:(id)i { return [[self under:i] count]; }
- (id)outlineView:(NSOutlineView *)o child:(NSInteger)n ofItem:(id)i { return [self under:i][n]; }
- (BOOL)outlineView:(NSOutlineView *)o isItemExpandable:(id)i { return [[i children] count] > 0; }
- (NSView *)outlineView:(NSOutlineView *)o viewForTableColumn:(NSTableColumn *)c item:(id)i {
    return [NSTextField labelWithString:[i name]];
}
- (void)outlineViewSelectionDidChange:(NSNotification *)n {
    NSInteger r = self.outline.selectedRow;
    say(@"selected %ld %@", r, r < 0 ? @"-" : [[self.outline itemAtRow:r] name]);
}
- (void)outlineViewItemDidExpand:(NSNotification *)n {
    say(@"expanded %@ rows %ld", [[[n userInfo] objectForKey:@"NSObject"] name], self.outline.numberOfRows);
}
- (void)outlineViewItemDidCollapse:(NSNotification *)n {
    say(@"collapsed %@ rows %ld", [[[n userInfo] objectForKey:@"NSObject"] name], self.outline.numberOfRows);
}
@end

// ---------------------------------------------------------------- fonts: names, styles, families that are not there
@interface Fonts : NSObject <NSApplicationDelegate> @end
@implementation Fonts
- (void)start {
    NSFontManager *m = [NSFontManager sharedFontManager];
    NSFont *f[] = {[NSFont fontWithName:@"Menlo" size:13], [NSFont fontWithName:@"Menlo-BoldItalic" size:13],
                   [NSFont fontWithName:@"Times New Roman" size:18], [NSFont fontWithName:@"Helvetica-Oblique" size:15],
                   [NSFont systemFontOfSize:13], [m convertFont:[NSFont systemFontOfSize:13] toHaveTrait:1],
                   [m convertFont:[NSFont fontWithName:@"Monaco" size:10] toSize:16], [NSFont fontWithName:@"No Such" size:9]};
    for (int i = 0; i < 8; i++) {
        say(@"%@ / %@ / %@ %g fixed %d traits %lu", f[i].fontName, f[i].familyName, f[i].displayName, f[i].pointSize,
            f[i].fixedPitch, [m traitsOfFont:f[i]]);
        if (!f[i]) continue;
        NSTextField *l = [NSTextField labelWithString:[NSString stringWithFormat:@"%@ iiiWWW", f[i].displayName]];
        l.font = f[i];
        l.frame = NSMakeRect(20, 250 - i * 30, 360, 26);
        [root addSubview:l];
    }
    say(@"families %d", [[m availableFontFamilies] count] > 15);
}
- (void)about:(id)sender {
    [[NSFontManager sharedFontManager] setSelectedFont:[NSFont fontWithName:@"Menlo" size:13] isMultiple:NO];
    [[NSFontManager sharedFontManager] orderFrontFontPanel:nil];
}
- (void)changeFont:(NSFontManager *)m {
    NSFont *f = [m convertFont:[NSFont systemFontOfSize:10]];
    say(@"chosen %@ %g, selected %@", f.fontName, f.pointSize, [m selectedFont].fontName);
}
@end

// ---------------------------------------------------------------- a text view: typing, selecting, undo, its delegate
@interface Editor : NSObject <NSApplicationDelegate> @property (strong) NSTextView *text; @property int changes; @end
@implementation Editor
- (void)start {
    NSScrollView *scroll = [[NSScrollView alloc] initWithFrame:NSMakeRect(20, 20, 360, 260)];
    scroll.hasVerticalScroller = YES;
    NSTextView *t = self.text = [[NSTextView alloc] initWithFrame:NSMakeRect(0, 0, 345, 260)];
    t.allowsUndo = YES;
    t.delegate = self;
    t.font = [NSFont fontWithName:@"Menlo" size:13];
    t.string = @"The quick brown fox jumps over the lazy dog, and then it does so again.\nSecond line\nThird";
    scroll.documentView = t;
    [root addSubview:scroll];
    [win makeFirstResponder:t];
    t.selectedRange = NSMakeRange(0, 0);
    say(@"font %@, length %lu, container %g", [t.textStorage attribute:NSFontAttributeName atIndex:3 effectiveRange:0] ?
        @"kept" : @"lost", [t.textStorage length], t.textContainer.containerSize.width);
    __block int lines = 0;
    [t.layoutManager enumerateLineFragmentsForGlyphRange:NSMakeRange(0, [t.textStorage length])
        usingBlock:^(NSRect r, NSRect used, NSTextContainer *c, NSRange range, BOOL *stop) {
            say(@"line %d at %lu+%lu", lines++, range.location, range.length);
        }];
}
- (BOOL)textView:(NSTextView *)t shouldChangeTextInRange:(NSRange)r replacementString:(NSString *)s {
    return !s || strcmp([s UTF8String], "#");               /* no # allowed */
}
- (BOOL)textView:(NSTextView *)t doCommandBySelector:(SEL)s {
    if (s != @selector(cancelOperation:)) return NO;
    say(@"escape");
    return YES;
}
- (void)textDidBeginEditing:(NSNotification *)n { say(@"begin"); }
- (void)textDidChange:(NSNotification *)n { self.changes++; }
- (void)textViewDidChangeSelection:(NSNotification *)n { }
- (void)about:(id)s {                                       /* Command-I: how things stand */
    NSRange r = self.text.selectedRange;
    NSString *all = self.text.string;
    say(@"%lu+%lu changes %d \"%@\"", r.location, r.length, self.changes, all);
}
- (void)undo:(id)s { [[self.text undoManager] undo]; }
- (void)redo:(id)s { [[self.text undoManager] redo]; }
@end

// ---------------------------------------------------------------- styled text: layout, RTF, HTML, drawing
@interface Styled : NSView @property (strong) NSAttributedString *text; @end
@implementation Styled
- (void)drawRect:(NSRect)r { [self.text drawInRect:NSMakeRect(0, 0, self.bounds.size.width, self.bounds.size.height)]; }
@end
static NSData *bytes(const char *s) { return [[NSString stringWithUTF8String:s] dataUsingEncoding:4]; }
@interface Rich : NSObject <NSApplicationDelegate> @property (strong) NSTextView *text; @end
@implementation Rich
- (void)textStorage:(NSTextStorage *)s didProcessEditing:(NSUInteger)mask range:(NSRange)r changeInLength:(NSInteger)d {
    say(@"edited %lu %lu+%lu by %ld", mask, r.location, r.length, d);
}
- (BOOL)textView:(NSTextView *)t clickedOnLink:(id)link atIndex:(NSUInteger)i {
    say(@"link %@ at %lu", link, i);
    return YES;
}
- (void)start {
    NSTextView *t = self.text = [[NSTextView alloc] initWithFrame:NSMakeRect(20, 130, 360, 160)];
    t.delegate = self;
    [root addSubview:t];
    NSTextStorage *s = t.textStorage;
    s.delegate = self;
    NSAttributedString *html = [[NSAttributedString alloc] initWithHTML:bytes(
        "<h2>Title</h2><p>Some <b>bold</b>, <i>italic</i> and <span style='color:#c00000'>red</span> text with a "
        "<a href='https://example.org/'>link</a>.</p><ul><li>First thing</li><li>Second <code>thing()</code></li></ul>")
        documentAttributes:0];
    [s appendAttributedString:html];
    [s beginEditing];
    [s addAttribute:NSBackgroundColorAttributeName value:[NSColor colorWithCalibratedRed:1 green:1 blue:0.4 alpha:1]
              range:NSMakeRange(11, 4)];
    [s replaceCharactersInRange:NSMakeRange(0, 5) withString:@"A title"];
    [s endEditing];
    say(@"%@", s.string);
    NSData *rtf = [s RTFFromRange:NSMakeRange(0, [s length]) documentAttributes:0];
    NSAttributedString *back = [[NSAttributedString alloc] initWithRTF:rtf documentAttributes:0];
    say(@"rtf same text %d", [back.string isEqualToString:s.string]);

    NSMutableParagraphStyle *right = [NSMutableParagraphStyle new];
    right.alignment = 2;
    Styled *v = [[Styled alloc] initWithFrame:NSMakeRect(20, 10, 360, 110)];
    NSMutableAttributedString *a = [[NSMutableAttributedString alloc] initWithString:@"Drawn in a view, wrapped over "
        "several lines because it is long\nat the right\n" attributes:@{NSFontAttributeName: [NSFont systemFontOfSize:20]}];
    [a addAttribute:NSParagraphStyleAttributeName value:right range:NSMakeRange(63, 12)];
    [a addAttribute:NSUnderlineStyleAttributeName value:[NSNumber numberWithInt:1] range:NSMakeRange(0, 5)];
    v.text = a;
    [root addSubview:v];
    NSRect r = [a boundingRectWithSize:(NSSize){360, 1000} options:1];
    say(@"one line %d, wrapped %d", a.size.height > 40 && a.size.height < 55, r.size.height > 65 && r.size.width <= 360);
}
- (void)about:(id)sender { }
@end

// ---------------------------------------------------------------- an exception nobody catches in an action
@interface Raise : NSObject
@property int clicks;
@end
@implementation Raise
- (void)start {
    NSButton *b = [NSButton buttonWithTitle:@"Raise" target:self action:@selector(go:)];
    b.frame = NSMakeRect(20, 20, 100, 30);
    [root addSubview:b];
}
- (void)go:(id)sender {
    self.clicks++;
    say(@"click %d", self.clicks);
    @try { if (self.clicks != 2) [@[@"a"] objectAtIndex:3]; }
    @finally { say(@"finally"); }
    say(@"no exception");
}
- (void)about:(id)sender { }
@end

// ---------------------------------------------------------------- open and save panels
extern SEL NSSelectorFromString(NSString *);
extern Class NSClassFromString(NSString *);
@interface NSURLRequest : NSObject
@property (readonly) NSURL *URL;
@end
@interface NSError : NSObject
@property (readonly) NSString *domain;
@property (readonly) NSInteger code;
@end
@interface NSString (Panels)
- (NSString *)stringByAppendingFormat:(NSString *)f, ...;
- (NSString *)substringToIndex:(NSUInteger)i;
@end
@interface NSSavePanel : NSWindow
+ (NSSavePanel *)savePanel;
@property (copy) NSArray *allowedFileTypes;
@property (copy) NSString *nameFieldStringValue;
@property (readonly) NSURL *URL;
- (NSInteger)runModal;
- (void)beginSheetModalForWindow:(NSWindow *)w completionHandler:(void (^)(NSInteger code))h;
@end
@interface NSOpenPanel : NSSavePanel
+ (NSOpenPanel *)openPanel;
@property BOOL allowsMultipleSelection, canChooseDirectories;
@property (readonly) NSArray *URLs;
@end

static NSString *joined(NSArray *list) {
    NSString *s = @"";
    for (NSString *x in list) s = [s stringByAppendingFormat:@"%@ ", x];
    return s;
}

@interface Panels : NSObject @end
@implementation Panels
- (void)start {
    NSArray *titles = @[@"Open", @"Save", @"Sheet"];
    for (int i = 0; i < 3; i++) {
        NSButton *b = [NSButton buttonWithTitle:titles[i] target:self action:NSSelectorFromString([titles[i] stringByAppendingString:@":"])];
        b.frame = NSMakeRect(20 + 110 * i, 20, 100, 30);
        [root addSubview:b];
    }
}
- (void)Open:(id)sender {
    NSOpenPanel *p = [NSOpenPanel openPanel];
    say(@"defaults %d %d", p.allowsMultipleSelection, p.canChooseDirectories);
    p.allowsMultipleSelection = YES;
    p.allowedFileTypes = @[@"txt", @"public.png"];
    NSInteger code = [p runModal];
    say(@"open %d: %@", (int)code, joined([p.URLs valueForKey:@"path"]));
}
- (void)Save:(id)sender {
    NSSavePanel *p = [NSSavePanel savePanel];
    p.nameFieldStringValue = @"notes";
    p.allowedFileTypes = @[@"md"];
    NSInteger code = [p runModal];
    say(@"save %d: %@ %@", (int)code, p.URL.path, p.nameFieldStringValue);
}
- (void)Sheet:(id)sender {
    NSOpenPanel *p = [NSOpenPanel openPanel];
    p.canChooseDirectories = YES;
    [p beginSheetModalForWindow:win completionHandler:^(NSInteger code) { say(@"sheet %d: %@", (int)code, p.URL.path); }];
    say(@"sheet begun");
}
@end

// ---------------------------------------------------------------- web views
@interface WKNavigationAction : NSObject
@property (readonly) NSURLRequest *request;
@property (readonly) NSInteger navigationType;
@end
@interface WKWebView : NSView
- (instancetype)initWithFrame:(NSRect)r configuration:(id)c;
- (id)loadHTMLString:(NSString *)html baseURL:(NSURL *)url;
- (void)evaluateJavaScript:(NSString *)s completionHandler:(void (^)(id result, NSError *error))h;
@property (weak) id navigationDelegate;
@property (readonly) NSString *title;
@property (readonly) NSURL *URL;
@property (readonly) BOOL canGoBack;
- (id)goBack;
@end

@interface Web : NSObject @property (strong) WKWebView *web; @end
@implementation Web
- (void)start {
    self.web = [[NSClassFromString(@"WKWebView") alloc] initWithFrame:root.bounds configuration:nil];
    self.web.navigationDelegate = self;
    [root addSubview:self.web];
    [self.web loadHTMLString:@"<title>One</title><h1>First page</h1><p>Some <b>bold</b> text.</p>"
                              "<p><a href='data:text/html,%3Ctitle%3ETwo%3C/title%3E%3Cp%3ESecond%3C/p%3E'>next</a>"
                     baseURL:[NSURL URLWithString:@"https://example.com/a/index.html"]];
    NSButton *b = [NSButton buttonWithTitle:@"Back" target:self action:@selector(back:)];
    b.frame = NSMakeRect(290, 10, 100, 30);
    [root addSubview:b];
}
- (void)webView:(WKWebView *)w decidePolicyForNavigationAction:(WKNavigationAction *)a
    decisionHandler:(void (^)(NSInteger))decide {
    say(@"decide %@ type %d", [a.request.URL.absoluteString substringToIndex:12], (int)a.navigationType);
    decide(1);
}
- (void)webView:(WKWebView *)w didFinishNavigation:(id)n {
    say(@"finished %@ back %d", w.title, w.canGoBack);
    if (!w.canGoBack) [w evaluateJavaScript:@"1+1" completionHandler:^(id result, NSError *e) {
        say(@"script %@ %@ %d", result, e.domain, (int)e.code);
    }];
}
- (void)back:(id)sender { [self.web goBack]; }
@end

// ---------------------------------------------------------------- a web view's observers, history, own scheme, answers, files, cookies
@interface WKWebView (Site)
- (id)loadRequest:(NSURLRequest *)r;
- (id)goToBackForwardListItem:(id)item;
@property (readonly) id backForwardList;
@end
@interface NSObject (Site)
+ (id)defaultDataStore; + (id)requestWithURL:(NSURL *)u; - (NSString *)stringByAppendingPathComponent:(NSString *)s;
- (id)httpCookieStore;
- (void)setURLSchemeHandler:(id)h forURLScheme:(NSString *)s;
- (id)currentItem; - (id)backItem; - (id)forwardItem; - (NSArray *)backList; - (NSArray *)forwardList;
- (NSString *)title; - (NSURL *)URL; - (NSString *)host; - (NSString *)protocol; - (NSInteger)port;
- (id)securityOrigin; - (id)targetFrame; - (NSURLRequest *)request; - (id)response; - (BOOL)canShowMIMEType;
- (void)didReceiveResponse:(id)r; - (void)didReceiveData:(NSData *)d; - (void)didFinish;
- (void)setDelegate:(id)d;
- (void)getAllCookies:(void (^)(NSArray *))h;
- (NSString *)name; - (NSString *)value;
- (id)initWithURL:(NSURL *)u MIMEType:(NSString *)m expectedContentLength:(NSInteger)n textEncodingName:(NSString *)e;
- (NSString *)MIMEType; - (NSString *)suggestedFilename;
@end

@interface Site : NSObject @property (strong) WKWebView *web; @property int pages; @end
@implementation Site
- (void)start {
    id c = [NSClassFromString(@"WKWebViewConfiguration") new];
    [c setURLSchemeHandler:self forURLScheme:@"mine"];
    self.web = [[NSClassFromString(@"WKWebView") alloc] initWithFrame:root.bounds configuration:c];
    self.web.navigationDelegate = self;
    for (NSString *key in @[@"title", @"loading", @"canGoBack"]) [self.web addObserver:self forKeyPath:key options:1 context:0];
    [root addSubview:self.web];
    [self load:@"mine://home/start"];
}
- (void)load:(NSString *)u { [self.web loadRequest:[(id)NSClassFromString(@"NSURLRequest") requestWithURL:[NSURL URLWithString:u]]]; }
- (void)observeValueForKeyPath:(NSString *)key ofObject:(id)o change:(NSDictionary *)c context:(void *)x {
    say(@"%@ is %@", key, c[@"new"]);
}
- (void)webView:(id)w startURLSchemeTask:(id)task {
    NSURL *u = [task request].URL;
    say(@"asked for %@", u.absoluteString);
    [task didReceiveResponse:[[NSClassFromString(@"NSURLResponse") alloc] initWithURL:u MIMEType:@"text/html" expectedContentLength:-1 textEncodingName:@"utf-8"]];
    [task didReceiveData:[@"<title>Mine</title><p>" dataUsingEncoding:4]];
    [task didReceiveData:[@"made here</p>" dataUsingEncoding:4]];
    [task didFinish];
}
- (void)webView:(WKWebView *)w decidePolicyForNavigationAction:(id)a decisionHandler:(void (^)(NSInteger))decide { decide(3); }
- (void)webView:(WKWebView *)w decidePolicyForNavigationResponse:(id)r decisionHandler:(void (^)(NSInteger))decide {
    say(@"answer %@ can show %d", [[r response] MIMEType], [r canShowMIMEType]);
    decide([r canShowMIMEType] ? 1 : 2);
}
- (void)webView:(WKWebView *)w didFinishNavigation:(id)n {
    NSArray *arguments = [NSProcessInfo processInfo].arguments;
    id list = w.backForwardList;
    say(@"at %@ back %d %@ forward %d %@", [[list currentItem] title], (int)[list backList].count, [[list backItem] title],
        (int)[list forwardList].count, [[list forwardItem] title]);
    self.pages++;
    if (self.pages == 1) [self load:arguments[2]];
    if (self.pages == 2) [w goToBackForwardListItem:[list backItem]];
    if (self.pages == 3) [self load:[arguments[2] stringByAppendingString:@"file.bin"]];
}
- (void)webView:(WKWebView *)w didFailProvisionalNavigation:(id)n withError:(NSError *)e { say(@"failed %@ %d", e.domain, (int)e.code); }
- (void)webView:(WKWebView *)w navigationResponse:(id)r didBecomeDownload:(id)d { [d setDelegate:self]; }
- (void)download:(id)d decideDestinationUsingResponse:(id)r suggestedFilename:(NSString *)name completionHandler:(void (^)(NSURL *))to {
    say(@"file %@", name);
    to([NSURL fileURLWithPath:[[NSProcessInfo processInfo].arguments[3] stringByAppendingPathComponent:name]]);
}
- (void)downloadDidFinish:(id)d {
    [[[NSClassFromString(@"WKWebsiteDataStore") defaultDataStore] httpCookieStore] getAllCookies:^(NSArray *all) {
        for (id c in all) say(@"cookie %@ is %@", [c name], [c value]);
    }];
}
@end

// ---------------------------------------------------------------- drawing: paths, clips, gradients, text, images
static NSColor *rgb(CGFloat r, CGFloat g, CGFloat b) { return [NSColor colorWithCalibratedRed:r green:g blue:b alpha:1]; }
static NSAttributedString *text(NSString *s, CGFloat size) {
    return [[NSAttributedString alloc] initWithString:s attributes:@{NSFontAttributeName: [NSFont systemFontOfSize:size]}];
}
static void rainbow(void *info, const CGFloat *in, CGFloat *out) {
    out[0] = in[0]; out[1] = 1 - in[0]; out[2] = *(CGFloat *)info; out[3] = 1;
}
/* the pixel (x, y from the bottom) of a bitmap */
static NSString *pixel(const unsigned char *data, int width, int height, int x, int y) {
    const unsigned char *p = data + ((height - 1 - y) * width + x) * 4;
    return [NSString stringWithFormat:@"%d,%d,%d,%d", p[0] / 16, p[1] / 16, p[2] / 16, p[3] / 16];
}

@interface Canvas : NSView @end
@implementation Canvas
- (void)drawRect:(NSRect)dirty {
    [[NSColor whiteColor] set];
    NSRectFill(self.bounds);
    CGContextRef c = [NSGraphicsContext currentContext].CGContext;
    NSRect box = CGContextGetClipBoundingBox(c);
    say(@"flipped %d ctm %g clip %g,%g", [NSGraphicsContext currentContext].isFlipped, CGContextGetCTM(c).d,
        box.size.width, box.size.height);

    /* curves: a heart, filled and outlined with round joins */
    NSBezierPath *p = [NSBezierPath bezierPath];
    [p moveToPoint:NSMakePoint(60, 200)];
    [p curveToPoint:NSMakePoint(60, 260) controlPoint1:NSMakePoint(0, 240) controlPoint2:NSMakePoint(30, 290)];
    [p curveToPoint:NSMakePoint(60, 200) controlPoint1:NSMakePoint(90, 290) controlPoint2:NSMakePoint(120, 240)];
    [p closePath];
    [rgb(0.9, 0.2, 0.3) setFill];
    [rgb(0.4, 0, 0.1) setStroke];
    p.lineWidth = 4;
    p.lineJoinStyle = 1;
    [p fill];
    [p stroke];

    /* a ring with the even-odd rule, a dashed line with round caps */
    NSBezierPath *ring = [NSBezierPath bezierPathWithOvalInRect:NSMakeRect(120, 200, 70, 70)];
    [ring appendBezierPathWithRect:NSMakeRect(140, 220, 30, 30)];
    ring.windingRule = 1;
    [rgb(0.1, 0.5, 0.9) set];
    [ring fill];
    NSBezierPath *dash = [NSBezierPath bezierPath];
    [dash moveToPoint:NSMakePoint(20, 180)];
    [dash lineToPoint:NSMakePoint(190, 180)];
    dash.lineWidth = 5;
    dash.lineCapStyle = 1;
    [dash setLineDash:(CGFloat[]){1, 10} count:2 phase:0];
    [dash stroke];

    /* a gradient inside a clip, which ends with the saved state */
    [NSGraphicsContext saveGraphicsState];
    [[NSBezierPath bezierPathWithRoundedRect:NSMakeRect(210, 200, 80, 70) xRadius:20 yRadius:20] addClip];
    [[[NSGradient alloc] initWithColorsAndLocations:rgb(1, 1, 0), 0.0, rgb(1, 0.4, 0), 0.5, rgb(0.6, 0, 0.6), 1.0, nil]
        drawInRect:NSMakeRect(210, 200, 80, 70) angle:90];
    [NSGraphicsContext restoreGraphicsState];
    [[[NSGradient alloc] initWithStartingColor:rgb(1, 1, 1) endingColor:rgb(0, 0.3, 0.6)]
        drawInBezierPath:[NSBezierPath bezierPathWithOvalInRect:NSMakeRect(310, 200, 70, 70)]
        relativeCenterPosition:NSMakePoint(-0.3, 0.3)];

    /* a shadow, and a turned square */
    [NSGraphicsContext saveGraphicsState];
    NSShadow *shadow = [NSShadow new];
    shadow.shadowOffset = NSMakeSize(4, -4);
    shadow.shadowBlurRadius = 6;
    [shadow set];
    [rgb(0.3, 0.7, 0.3) set];
    [NSBezierPath fillRect:NSMakeRect(20, 110, 60, 50)];
    [NSGraphicsContext restoreGraphicsState];
    [NSGraphicsContext saveGraphicsState];
    NSAffineTransform *turn = [NSAffineTransform transform];
    [turn translateXBy:140 yBy:135];
    [turn rotateByDegrees:30];
    [turn concat];
    [rgb(0.9, 0.6, 0.1) set];
    NSRectFill(NSMakeRect(-20, -20, 40, 40));
    [rgb(0, 0, 0) set];
    NSFrameRectWithWidth(NSMakeRect(-20, -20, 40, 40), 2);
    [NSGraphicsContext restoreGraphicsState];

    /* images: drawn with the focus locked, by a block, a part of one, through a mask */
    NSImage *locked = [[NSImage alloc] initWithSize:NSMakeSize(40, 40)];
    [locked lockFocus];
    [rgb(0.2, 0.2, 0.8) set];
    NSRectFill(NSMakeRect(0, 0, 40, 20));
    [rgb(0.8, 0.8, 0.2) set];
    [[NSBezierPath bezierPathWithOvalInRect:NSMakeRect(10, 20, 20, 20)] fill];
    [locked unlockFocus];
    [locked drawInRect:NSMakeRect(200, 120, 40, 40)];
    [locked drawInRect:NSMakeRect(250, 120, 40, 40) fromRect:NSMakeRect(0, 0, 20, 20) operation:2 fraction:0.5];
    __block int drawn = 0;
    NSImage *block = [NSImage imageWithSize:NSMakeSize(40, 40) flipped:NO drawingHandler:^BOOL(NSRect r) {
        drawn++;
        [rgb(0.8, 0.1, 0.5) set];
        [[NSBezierPath bezierPathWithRoundedRect:r xRadius:12 yRadius:12] fill];
        return YES;
    }];
    [block drawInRect:NSMakeRect(300, 120, 40, 40)];
    [block drawInRect:NSMakeRect(350, 120, 40, 40)];
    say(@"drawn %d", drawn);

    /* CoreText and Quartz's own gradients */
    CGContextSetTextPosition(c, 20, 80);
    CTLineDraw(CTLineCreateWithAttributedString(text(@"A line of CoreText", 18)), c);
    CGContextSaveGState(c);
    CGContextTranslateCTM(c, 210, 80);
    CGContextScaleCTM(c, 1.5, 1.5);
    [@"One and a half" drawAtPoint:NSMakePoint(0, 0) withAttributes:@{NSFontAttributeName: [NSFont systemFontOfSize:12]}];
    CGContextRestoreGState(c);
    CTFramesetterRef setter = CTFramesetterCreateWithAttributedString(
        text(@"A frame of text set in lines as wide as the path it was given, cut off below.", 12));
    CTFrameRef frame = CTFramesetterCreateFrame(setter, (CFRange){0, 0}, CGPathCreateWithRect(NSMakeRect(20, 10, 150, 48), 0), 0);
    CTFrameDraw(frame, c);
    say(@"frame lines %d all %d", (int)CTFrameGetLines(frame).count, CTFrameGetVisibleStringRange(frame).length > 70);
    CGColorSpaceRef space = CGColorSpaceCreateDeviceRGB();
    CGGradientRef g = CGGradientCreateWithColorComponents(space, (CGFloat[]){1, 0, 0, 1, 0, 0, 1, 1}, 0, 2);
    CGContextSaveGState(c);
    CGContextClipToRect(c, NSMakeRect(200, 15, 50, 50));
    CGContextDrawLinearGradient(c, g, NSMakePoint(200, 15), NSMakePoint(250, 65), 0);
    CGContextRestoreGState(c);
    CGContextDrawRadialGradient(c, g, NSMakePoint(290, 40), 5, NSMakePoint(290, 40), 25, 0);
    CGFloat blue = 0.5;
    CGShadingRef s = CGShadingCreateAxial(space, NSMakePoint(330, 0), NSMakePoint(380, 0),
        CGFunctionCreate(&blue, 1, (CGFloat[]){0, 1}, 4, 0, &(CGFunctionCallbacks){0, rainbow, 0}), NO, NO);
    CGContextSaveGState(c);
    CGContextClipToRect(c, NSMakeRect(320, 15, 70, 50));
    CGContextDrawShading(c, s);
    CGContextRestoreGState(c);
}
@end

@interface Drawing : NSObject @end
@implementation Drawing
- (void)start {
    [root addSubview:[[Canvas alloc] initWithFrame:root.bounds]];
    /* paths */
    NSBezierPath *p = [NSBezierPath bezierPath];
    [p moveToPoint:NSMakePoint(10, 10)];
    [p relativeLineToPoint:NSMakePoint(20, 0)];
    [p relativeCurveToPoint:NSMakePoint(0, 40) controlPoint1:NSMakePoint(40, 0) controlPoint2:NSMakePoint(40, 40)];
    NSRect b = p.bounds, k = p.controlPointBounds;
    NSPoint at[3];
    NSUInteger kind = [p elementAtIndex:2 associatedPoints:at];
    say(@"path %d of %d at %g,%g control %g,%g", (int)kind, (int)p.elementCount, p.currentPoint.x, p.currentPoint.y, at[1].x, at[1].y);
    say(@"bounds %g %g control %g %g", b.size.width, b.size.height, k.size.width, k.size.height);
    [p closePath];
    say(@"inside %d %d", [p containsPoint:NSMakePoint(40, 30)], [p containsPoint:NSMakePoint(65, 30)]);
    [p.bezierPathByReversingPath elementAtIndex:0 associatedPoints:at];
    say(@"reversed from %g,%g", at[0].x, at[0].y);
    /* pixels */
    static unsigned char data[40 * 30 * 4];
    CGContextRef c = CGBitmapContextCreate(data, 40, 30, 8, 160, CGColorSpaceCreateDeviceRGB(), 1);
    CGContextSetRGBFillColor(c, 1, 0, 0, 1);
    CGContextSaveGState(c);
    CGContextAddRect(c, NSMakeRect(0, 0, 40, 30));
    CGContextAddEllipseInRect(c, NSMakeRect(10, 5, 20, 20));
    CGContextEOFillPath(c);
    CGContextAddEllipseInRect(c, NSMakeRect(10, 5, 20, 20));
    CGContextClip(c);
    CGContextSetRGBFillColor(c, 0, 0, 1, 1);
    CGContextFillRect(c, NSMakeRect(0, 0, 40, 15));
    CGContextRestoreGState(c);
    say(@"corner %@ clipped %@ empty %@", pixel(data, 40, 30, 1, 1), pixel(data, 40, 30, 20, 8), pixel(data, 40, 30, 20, 20));
    CGContextFillRect(c, NSMakeRect(18, 18, 4, 4));
    say(@"color back %@", pixel(data, 40, 30, 20, 20));
    [NSGraphicsContext saveGraphicsState];
    [NSGraphicsContext setCurrentContext:[NSGraphicsContext graphicsContextWithCGContext:c flipped:NO]];
    [rgb(0, 1, 0) set];
    NSRectFill(NSMakeRect(0, 25, 5, 5));
    [NSGraphicsContext restoreGraphicsState];
    say(@"appkit %@ context %d", pixel(data, 40, 30, 2, 27), [NSGraphicsContext currentContext] != nil);
    CGImageRef image = CGBitmapContextCreateImage(c);
    static unsigned char other[20 * 20 * 4];
    c = CGBitmapContextCreate(other, 20, 20, 8, 80, CGColorSpaceCreateDeviceRGB(), 1);
    CGContextTranslateCTM(c, 0, 20);
    CGContextScaleCTM(c, 1, -1);
    CGContextDrawImage(c, NSMakeRect(0, 0, 40, 30), image);
    say(@"turned over %@ %@", pixel(other, 20, 20, 1, 1), pixel(other, 20, 20, 1, 18));
    /* text */
    NSMutableAttributedString *a = [[NSMutableAttributedString alloc] initWithString:@"Hello wide world" attributes:@{NSFontAttributeName: [NSFont systemFontOfSize:14]}];
    [a addAttribute:NSFontAttributeName value:[NSFont boldSystemFontOfSize:14] range:NSMakeRange(6, 4)];
    CTLineRef line = CTLineCreateWithAttributedString(a);
    CGFloat up, down, x6 = CTLineGetOffsetForStringIndex(line, 6, 0);
    double width = CTLineGetTypographicBounds(line, &up, &down, 0);
    NSArray *runs = CTLineGetGlyphRuns(line);
    CTRunRef run = (__bridge CTRunRef)[runs objectAtIndex:1];
    long indices[4];
    CTRunGetStringIndices(run, (CFRange){0, 0}, indices);
    say(@"runs %d glyphs %d at %d last %d", (int)runs.count, (int)CTRunGetGlyphCount(run), (int)CTRunGetStringRange(run).location, (int)indices[3]);
    say(@"index %d %d in order %d", (int)CTLineGetStringIndexForPosition(line, NSMakePoint(x6 + 1, 0)),
        (int)CTLineGetStringIndexForPosition(line, NSMakePoint(9999, 0)), x6 > 0 && x6 < width && up > down);
    CTTypesetterRef t = CTTypesetterCreateWithAttributedString(a);
    say(@"break %d", (int)CTTypesetterSuggestLineBreak(t, 0, x6 + 5));
}
@end

// ---------------------------------------------------------------- bound: key-value observing, controllers, bindings
@interface Member : NSObject
@property (copy) NSString *first, *last;
@property BOOL member;
@property (readonly) NSString *full;
@property (strong) Member *boss;
@end
@implementation Member
+ (NSSet *)keyPathsForValuesAffectingFull { return [NSSet setWithObjects:@"first", @"last", nil]; }
- (NSString *)full { return [NSString stringWithFormat:@"%2$@, %1$@", self.first, self.last]; }
@end
static Member *person(NSString *first, NSString *last, BOOL member) {
    Member *p = [Member new];
    p.first = first; p.last = last; p.member = member;
    return p;
}

@interface Bound : NSObject <NSApplicationDelegate> {
    NSMutableArray *_people;
}
@property (strong) NSArrayController *list;
@property (strong) NSTableView *table;
@property (strong) NSTextField *name, *whole, *pref;
@property (strong) NSButton *check;
@end
@implementation Bound
- (void)observeValueForKeyPath:(NSString *)k ofObject:(id)o change:(NSDictionary *)c context:(void *)x {
    id new = c[@"new"], old = c[@"old"];
    if (c[@"indexes"]) say(@"%@ kind %@ at %lu", k, c[@"kind"], [c[@"indexes"] firstIndex]);
    else say(@"%@ kind %@ %@ -> %@", k, c[@"kind"], old, new);
}
- (void)show:(NSString *)what {
    say(@"%@: rows %ld selected %ld name '%@' (%@) whole '%@' check %ld %d", what, self.table.numberOfRows, self.table.selectedRow,
        self.name.stringValue, self.name.placeholderString, self.whole.stringValue, self.check.state, self.check.enabled);
}
- (void)start {
    /* observing: dependent keys, key paths, collections */
    Member *ann = person(@"Ann", @"Zed", YES), *bob = person(@"Bob", @"Young", NO), *cat = person(@"Cat", @"Xi", YES);
    [ann addObserver:self forKeyPath:@"full" options:3 context:0];
    ann.first = @"Anna";
    [ann removeObserver:self forKeyPath:@"full"];
    ann.first = @"Ann";
    [cat addObserver:self forKeyPath:@"boss.last" options:3 context:0];
    cat.boss = ann;
    ann.last = @"Zeta";
    cat.boss = bob;
    ann.last = @"Zed";
    bob.last = @"Yo";
    [cat removeObserver:self forKeyPath:@"boss.last"];
    _people = [NSMutableArray arrayWithArray:@[ann, bob]];
    [self addObserver:self forKeyPath:@"people" options:0 context:0];
    [[self mutableArrayValueForKey:@"people"] addObject:cat];
    [[self mutableArrayValueForKey:@"people"] removeObjectAtIndex:1];
    say(@"people %lu, last %@", _people.count, [_people.lastObject full]);
    [self removeObserver:self forKeyPath:@"people"];
    /* a table, a field, a label and a checkbox that follow an array controller */
    self.list = [NSArrayController new];
    self.list.objectClass = [Member class];
    [self.list bind:@"contentArray" toObject:self withKeyPath:@"people" options:nil];
    self.table = [[NSTableView alloc] initWithFrame:NSMakeRect(0, 0, 360, 100)];
    for (NSString *key in @[@"first", @"full"]) {
        NSTableColumn *c = [[NSTableColumn alloc] initWithIdentifier:key];
        c.width = 150;
        [self.table addTableColumn:c];
        [c bind:@"value" toObject:self.list withKeyPath:[NSString stringWithFormat:@"arrangedObjects.%@", key] options:nil];
    }
    NSScrollView *scroll = [[NSScrollView alloc] initWithFrame:NSMakeRect(20, 180, 360, 100)];
    scroll.documentView = self.table;
    [root addSubview:scroll];
    self.name = field(140, @"", nil);
    [self.name bind:@"value" toObject:self.list withKeyPath:@"selection.first" options:nil];
    self.whole = field(110, @"", nil);
    self.whole.editable = NO;
    [self.whole bind:@"value" toObject:self.list withKeyPath:@"selection.full" options:nil];
    self.check = [NSButton checkboxWithTitle:@"Member" target:nil action:0];
    self.check.frame = NSMakeRect(20, 80, 100, 18);
    [root addSubview:self.check];
    [self.check bind:@"value" toObject:self.list withKeyPath:@"selection.member" options:nil];
    [self show:@"start"];
    self.table.allowsMultipleSelection = YES;
    [self.list setSelectionIndexes:[NSIndexSet indexSetWithIndexesInRange:NSMakeRange(0, 2)]];
    [self show:@"two"];
    [self.list addObject:bob];
    [self show:@"added"];
    self.list.filterPredicate = [NSPredicate predicateWithFormat:@"first BEGINSWITH 'C'"];
    [self show:@"filtered"];
    self.list.filterPredicate = nil;
    [self.list removeObject:cat];
    [self show:@"removed"];
    /* the user defaults */
    [[NSUserDefaults standardUserDefaults] removeObjectForKey:@"pref"];
    self.pref = field(50, @"", nil);
    [self.pref bind:@"value" toObject:[NSUserDefaultsController sharedUserDefaultsController] withKeyPath:@"values.pref"
        options:@{@"NSNullPlaceholder": @"none"}];
    say(@"pref '%@' %@", self.pref.stringValue, self.pref.placeholderString);
    [[NSUserDefaults standardUserDefaults] setObject:@"set" forKey:@"pref"];
    say(@"pref '%@'", self.pref.stringValue);
    /* a stack that shares its room out */
    NSView *a = [NSView new], *b = [NSView new], *c = [NSView new];
    NSStackView *stack = [NSStackView stackViewWithViews:@[a, b, c]];
    stack.frame = NSMakeRect(20, 5, 320, 30);
    stack.spacing = 10;
    stack.distribution = 1;
    [root addSubview:stack];
    [root layoutSubtreeIfNeeded];
    say(@"stack %g %g %g", a.frame.size.width, b.frame.origin.x, c.frame.origin.x);
    b.hidden = YES;
    [root layoutSubtreeIfNeeded];
    say(@"stack %g %g", a.frame.size.width, c.frame.origin.x);
}
- (void)about:(id)s { [self show:@"now"]; say(@"model %@ %d", [_people[0] full], [_people[0] member]); }
@end

// ---------------------------------------------------------------- panes: split views, tabs, boxes
@interface Panes : NSObject <NSApplicationDelegate>
@property (strong) NSSplitView *split;
@property (strong) NSView *left, *right;
@property (strong) NSTabView *tabs;
@end
@implementation Panes
- (CGFloat)splitView:(NSSplitView *)v constrainMinCoordinate:(CGFloat)x ofSubviewAt:(NSInteger)i { return 80; }
- (BOOL)splitView:(NSSplitView *)v canCollapseSubview:(NSView *)s { return s == self.left; }
- (void)splitViewDidResizeSubviews:(NSNotification *)n { [self show:@"resized"]; }
- (void)show:(NSString *)what {
    NSRect l = self.left.frame, r = self.right.frame;
    say(@"%@: left %g right %g+%g collapsed %d", what, l.size.width, r.origin.x, r.size.width, [self.split isSubviewCollapsed:self.left]);
}
- (BOOL)tabView:(NSTabView *)t shouldSelectTabViewItem:(NSTabViewItem *)i { return ![i.identifier isEqual:@"no"]; }
- (void)tabView:(NSTabView *)t didSelectTabViewItem:(NSTabViewItem *)i {
    say(@"tab %@, view in it %d", i.label, i.view.superview == t);
}
- (void)start {
    self.split = [[NSSplitView alloc] initWithFrame:NSMakeRect(0, 180, 400, 120)];
    self.split.vertical = YES;
    self.split.dividerStyle = 2;
    self.left = [[NSView alloc] initWithFrame:NSMakeRect(0, 0, 100, 120)];
    self.right = [[NSView alloc] initWithFrame:NSMakeRect(101, 0, 299, 120)];
    [self.split addSubview:self.left];
    [self.split addSubview:self.right];
    [self.split adjustSubviews];
    [self show:@"start"];
    self.split.delegate = self;
    [root addSubview:self.split];
    [self.split setHoldingPriority:260 forSubviewAtIndex:0];
    self.split.frame = NSMakeRect(0, 180, 300, 120);
    [self.split setPosition:150 ofDividerAtIndex:0];
    self.split.frame = NSMakeRect(0, 180, 400, 120);
    self.tabs = [[NSTabView alloc] initWithFrame:NSMakeRect(0, 0, 240, 170)];
    self.tabs.delegate = self;
    for (NSString *name in @[@"One", @"Two", @"no"]) {
        NSTabViewItem *i = [[NSTabViewItem alloc] initWithIdentifier:name];
        i.label = name;
        i.view = [NSView new];
        [self.tabs addTabViewItem:i];
    }
    [root addSubview:self.tabs];
    NSRect c = self.tabs.contentRect;
    say(@"content %g,%g %gx%g", c.origin.x, c.origin.y, c.size.width, c.size.height);
    NSBox *box = [[NSBox alloc] initWithFrame:NSMakeRect(250, 40, 140, 100)];
    box.title = @"Group";
    [root addSubview:box];
    NSBox *line = [[NSBox alloc] initWithFrame:NSMakeRect(250, 20, 140, 5)];
    line.boxType = 2;
    [root addSubview:line];
    say(@"box holds %d", box.contentView.superview == box);
}
- (void)about:(id)s { [self show:@"now"]; }
@end

// ---------------------------------------------------------------- tools: a toolbar
@interface Tools : NSObject <NSApplicationDelegate>
@property BOOL locked;
@property (strong) NSToolbar *bar;
@end
@implementation Tools
- (NSArray *)toolbarDefaultItemIdentifiers:(NSToolbar *)t {
    return @[@"add", @"trash", @"NSToolbarFlexibleSpaceItem", @"find"];
}
- (NSToolbarItem *)toolbar:(NSToolbar *)t itemForItemIdentifier:(NSString *)i willBeInsertedIntoToolbar:(BOOL)b {
    NSToolbarItem *item = [[NSToolbarItem alloc] initWithItemIdentifier:i];
    item.label = i;
    if ([i isEqualToString:@"find"]) {
        NSTextField *f = [[NSTextField alloc] initWithFrame:NSMakeRect(0, 0, 80, 22)];
        item.view = f;
        item.minSize = NSMakeSize(80, 22);
        item.maxSize = NSMakeSize(120, 22);
        return item;
    }
    item.image = [NSImage imageWithSystemSymbolName:[i isEqualToString:@"add"] ? @"plus" : i accessibilityDescription:nil];
    item.target = self;
    item.action = @selector(press:);
    return item;
}
- (BOOL)validateToolbarItem:(NSToolbarItem *)i { return !self.locked || [i.itemIdentifier isEqualToString:@"add"]; }
- (void)press:(NSToolbarItem *)i { self.locked = YES; say(@"pressed %@", i.itemIdentifier); }
- (void)start {
    self.bar = [[NSToolbar alloc] initWithIdentifier:@"bar"];
    self.bar.delegate = self;
    self.bar.displayMode = 1;
    win.toolbar = self.bar;
    NSButton *b = [NSButton buttonWithTitle:@"Below" target:self action:@selector(below:)];
    b.frame = NSMakeRect(20, 260, 100, 32);
    [root addSubview:b];
}
- (void)below:(id)s {
    NSRect r = [[self.bar.items[3] view] frame];
    say(@"below: content %g items %lu field %g at %g", root.frame.size.height, self.bar.items.count, r.size.width, r.origin.x);
}
- (void)about:(id)s {
    [self.bar removeItemAtIndex:0];
    [self.bar insertItemWithItemIdentifier:@"add" atIndex:1];
    self.bar.visible = !self.bar.visible;
    say(@"visible %d first %@", self.bar.visible, [self.bar.items[0] itemIdentifier]);
}
@end

// ---------------------------------------------------------------- drops: pasteboards, dragging views, files and rows
@interface Card : NSView @end
@implementation Card
- (void)drawRect:(NSRect)r { [[NSColor colorWithCalibratedRed:1 green:0 blue:0 alpha:1] set]; NSRectFill(self.bounds); }
- (void)mouseDown:(NSEvent *)e {}
- (void)mouseDragged:(NSEvent *)e {
    NSPasteboardItem *item = [NSPasteboardItem new];
    [item setString:@"a card" forType:NSPasteboardTypeString];
    NSDraggingItem *d = [[NSDraggingItem alloc] initWithPasteboardWriter:item];
    [d setDraggingFrame:self.bounds contents:nil];
    [self beginDraggingSessionWithItems:@[d] event:e source:self];
}
- (NSUInteger)draggingSession:(id)s sourceOperationMaskForDraggingContext:(NSInteger)c { return 1 | 16; }
- (void)draggingSession:(id)s endedAtPoint:(NSPoint)p operation:(NSUInteger)o { say(@"ended with %lu", o); }
@end
@interface Slot : NSView @end
@implementation Slot
- (void)drawRect:(NSRect)r { [[NSColor colorWithCalibratedRed:0 green:0 blue:1 alpha:1] set]; NSRectFill(self.bounds); }
- (NSUInteger)draggingEntered:(id)i { say(@"entered, mask %lu, mine %d", [i draggingSourceOperationMask], [i draggingSource] != nil); return 1; }
- (void)draggingExited:(id)i { say(@"exited"); }
- (BOOL)performDragOperation:(id)i {
    NSPasteboard *pb = [i draggingPasteboard];
    NSArray *urls = [pb readObjectsForClasses:@[[NSURL class]] options:nil];
    if (urls.count) say(@"dropped %lu files, first %@, old names %lu", urls.count, [urls[0] lastPathComponent],
                        [[pb propertyListForType:NSFilenamesPboardType] count]);
    else say(@"dropped '%@'", [pb stringForType:NSPasteboardTypeString]);
    return YES;
}
@end
@interface Drops : NSObject <NSApplicationDelegate>
@property (strong) NSMutableArray *names;
@property (strong) NSTableView *table;
@end
@implementation Drops
- (void)pasteboard:(NSPasteboard *)pb provideDataForType:(NSString *)t { [pb setString:@"promised" forType:t]; }
- (NSInteger)numberOfRowsInTableView:(NSTableView *)t { return self.names.count; }
- (id)tableView:(NSTableView *)t objectValueForTableColumn:(NSTableColumn *)c row:(NSInteger)r { return self.names[r]; }
- (id)tableView:(NSTableView *)t pasteboardWriterForRow:(NSInteger)r { return self.names[r]; }
- (NSUInteger)tableView:(NSTableView *)t validateDrop:(id)i proposedRow:(NSInteger)r proposedDropOperation:(NSUInteger)o {
    return o == 1 && [i draggingSource] == t ? 16 : 0;
}
- (BOOL)tableView:(NSTableView *)t acceptDrop:(id)i row:(NSInteger)r dropOperation:(NSUInteger)o {
    NSString *name = [[i draggingPasteboard] stringForType:NSPasteboardTypeString];
    NSInteger from = 0;
    while (![self.names[from] isEqualToString:name]) from++;
    [self.names removeObjectAtIndex:from];
    [self.names insertObject:name atIndex:r > from ? r - 1 : r];
    [t reloadData];
    say(@"row %ld to %ld: %@", from, r, [self.names componentsJoinedByString:@" "]);
    return YES;
}
- (void)start {
    NSPasteboard *pb = [NSPasteboard pasteboardWithName:@"mine"];
    [pb clearContents];
    [pb writeObjects:@[@"one", [NSURL fileURLWithPath:@"/tmp/two.txt"]]];
    say(@"items %lu string %@ url %@", [[pb pasteboardItems] count], [pb stringForType:NSStringPboardType],
        [[pb readObjectsForClasses:@[[NSURL class]] options:nil][0] path]);
    say(@"available %d %d", [pb availableTypeFromArray:@[@"nothing", NSFilenamesPboardType]] != nil,
        [pb availableTypeFromArray:@[@"nothing"]] != nil);
    [pb declareTypes:@[NSStringPboardType] owner:self];
    say(@"promise %@", [pb stringForType:NSPasteboardTypeString]);
    Card *card = [[Card alloc] initWithFrame:NSMakeRect(20, 220, 40, 40)];
    Slot *slot = [[Slot alloc] initWithFrame:NSMakeRect(120, 200, 80, 80)];
    [slot registerForDraggedTypes:@[NSPasteboardTypeString, NSPasteboardTypeFileURL]];
    [root addSubview:card];
    [root addSubview:slot];
    self.names = [NSMutableArray arrayWithArray:@[@"red", @"green", @"blue"]];
    self.table = [[NSTableView alloc] initWithFrame:NSMakeRect(0, 0, 160, 100)];
    NSTableColumn *c = [[NSTableColumn alloc] initWithIdentifier:@"name"];
    c.width = 150;
    [self.table addTableColumn:c];
    self.table.headerView = nil;
    self.table.dataSource = self;
    [self.table registerForDraggedTypes:@[NSPasteboardTypeString]];
    NSScrollView *scroll = [[NSScrollView alloc] initWithFrame:NSMakeRect(20, 20, 180, 120)];
    scroll.documentView = self.table;
    [root addSubview:scroll];
}
@end

// ---------------------------------------------------------------- tree: what views and controllers hear
@interface Leaf : NSView @end
@implementation Leaf
- (void)viewWillMoveToWindow:(NSWindow *)w { say(@"will move to %@", w ? w.title : @"no window"); }
- (void)viewDidMoveToWindow { say(@"moved to %@", self.window ? self.window.title : @"no window"); }
- (void)viewWillMoveToSuperview:(NSView *)v { say(@"will move into %@", v ? @"a view" : @"nothing"); }
- (void)viewDidMoveToSuperview { say(@"moved into %@", self.superview ? @"a view" : @"nothing"); }
@end
@interface Page : NSViewController @end
@implementation Page
- (void)loadView { self.view = [[NSView alloc] initWithFrame:NSMakeRect(0, 0, 120, 60)]; }
- (void)viewDidLoad { [super viewDidLoad]; say(@"loaded"); }
- (void)viewWillAppear { say(@"will appear"); }
- (void)viewDidAppear { say(@"appeared"); }
- (void)viewWillDisappear { say(@"will disappear"); }
- (void)viewDidDisappear { say(@"disappeared"); }
@end
@interface Tree : NSObject <NSApplicationDelegate>
@property (strong) Page *page;
@property (strong) NSPopover *popover;
@property (strong) NSAnimation *animation;
@property (strong) NSView *anchor;
@end
@implementation Tree
- (void)popoverDidShow:(id)n { say(@"popover shown"); }
- (BOOL)popoverShouldClose:(id)p { say(@"popover asked"); return YES; }
- (void)popoverDidClose:(id)n { say(@"popover closed"); }
- (void)animationDidEnd:(NSAnimation *)a {
    say(@"animated to %.0f, hidden %d", self.anchor.frame.origin.x, self.anchor.isHidden);
}
- (void)start {
    NSView *box = [[NSView alloc] initWithFrame:NSMakeRect(10, 10, 100, 100)];
    Leaf *leaf = [[Leaf alloc] initWithFrame:NSMakeRect(0, 0, 10, 10)];
    [box addSubview:leaf];
    [root addSubview:box];
    [box removeFromSuperview];
    [leaf removeFromSuperview];
    self.page = [Page new];
    [root addSubview:self.page.view];
    say(@"-- showing");
}
- (void)applicationDidFinishLaunching:(id)n {
    [self.page.view removeFromSuperview];
    say(@"-- popover");
    self.anchor = [[NSView alloc] initWithFrame:NSMakeRect(150, 100, 60, 20)];
    [root addSubview:self.anchor];
    self.popover = [NSPopover new];
    self.popover.contentViewController = self.page;
    self.popover.delegate = self;
    self.popover.behavior = 1;
    [self.popover showRelativeToRect:NSMakeRect(0, 0, 0, 0) ofView:self.anchor preferredEdge:3];
    NSRect f = self.page.view.window.frame;
    say(@"popover at %.0f,%.0f %.0fx%.0f shown %d", f.origin.x, f.origin.y, f.size.width, f.size.height, self.popover.isShown);
    self.animation = [[NSViewAnimation alloc] initWithViewAnimations:@[@{NSViewAnimationTargetKey: self.anchor,
        NSViewAnimationEndFrameKey: [NSValue valueWithRect:NSMakeRect(250, 100, 60, 20)],
        NSViewAnimationEffectKey: NSViewAnimationFadeOutEffect}]];
    self.animation.delegate = self;
    self.animation.animationBlockingMode = 1;
    [self.animation startAnimation];
}
@end

// ---------------------------------------------------------------- predicates: a predicate editor
@interface Predicates : NSObject <NSApplicationDelegate>
@property (strong) NSPredicateEditor *editor;
@end
@implementation Predicates
- (void)changed:(id)s { say(@"now %@", [[self.editor objectValue] predicateFormat]); }
- (void)start {
    self.editor = [[NSPredicateEditor alloc] initWithFrame:NSMakeRect(0, 100, 400, 200)];
    NSArray *texts = @[[NSExpression expressionForKeyPath:@"name"], [NSExpression expressionForKeyPath:@"artist"]];
    NSArray *kinds = @[[NSExpression expressionForConstantValue:@"rock"], [NSExpression expressionForConstantValue:@"jazz"]];
    self.editor.rowTemplates = @[
        [[NSPredicateEditorRowTemplate alloc] initWithCompoundTypes:@[@1, @2, @0]],
        [[NSPredicateEditorRowTemplate alloc] initWithLeftExpressions:texts rightExpressionAttributeType:700 modifier:0
                                                            operators:@[@99, @4] options:1],
        [[NSPredicateEditorRowTemplate alloc] initWithLeftExpressions:@[[NSExpression expressionForKeyPath:@"year"]]
                                         rightExpressionAttributeType:200 modifier:0 operators:@[@4, @2] options:0],
        [[NSPredicateEditorRowTemplate alloc] initWithLeftExpressions:@[[NSExpression expressionForKeyPath:@"genre"]]
                                                     rightExpressions:kinds modifier:0 operators:@[@4, @5] options:0]];
    self.editor.target = self;
    self.editor.action = @selector(changed:);
    [root addSubview:self.editor];
    [self.editor setObjectValue:[NSPredicate predicateWithFormat:
        @"name CONTAINS[c] 'love' AND (year > 1990 OR genre == 'jazz')"]];
    say(@"%ld rows: %@", self.editor.numberOfRows, [[self.editor objectValue] predicateFormat]);
}
@end

// ---------------------------------------------------------------- bitmaps: representations, pixels, PDF
@interface Swatch : NSView @end
@implementation Swatch
- (void)drawRect:(NSRect)r { [[NSColor colorWithCalibratedRed:0 green:1 blue:0 alpha:1] set]; NSRectFill(NSMakeRect(0, 0, 10, 20)); }
@end
@interface Bitmaps : NSObject <NSApplicationDelegate> @end
@implementation Bitmaps
- (NSString *)at:(NSBitmapImageRep *)r x:(NSInteger)x y:(NSInteger)y {
    NSColor *c = [r colorAtX:x y:y];
    return [NSString stringWithFormat:@"%.0f %.0f %.0f %.0f", c.redComponent * 255, c.greenComponent * 255,
            c.blueComponent * 255, c.alphaComponent * 255];
}
- (NSBitmapImageRep *)make {
    return [[NSBitmapImageRep alloc] initWithBitmapDataPlanes:NULL pixelsWide:20 pixelsHigh:10 bitsPerSample:8
        samplesPerPixel:4 hasAlpha:YES isPlanar:NO colorSpaceName:NSCalibratedRGBColorSpace bytesPerRow:0 bitsPerPixel:0];
}
- (void)start {
    NSBitmapImageRep *rep = [self make];
    say(@"%ld x %ld, row %ld, pixel %ld, samples %ld, alpha %d", rep.pixelsWide, rep.pixelsHigh, rep.bytesPerRow,
        rep.bitsPerPixel, rep.samplesPerPixel, rep.hasAlpha);
    unsigned char *p = rep.bitmapData + 2 * rep.bytesPerRow + 3 * 4;
    p[0] = 200; p[1] = 100; p[2] = 50; p[3] = 255;
    [rep setColor:[NSColor colorWithCalibratedRed:0 green:0 blue:1 alpha:1] atX:4 y:2];
    say(@"by hand %@, set %@, empty %@, blue byte %d", [self at:rep x:3 y:2], [self at:rep x:4 y:2], [self at:rep x:0 y:0], p[6]);
    [NSGraphicsContext saveGraphicsState];
    [NSGraphicsContext setCurrentContext:[NSGraphicsContext graphicsContextWithBitmapImageRep:rep]];
    [[NSColor colorWithCalibratedRed:1 green:0 blue:0 alpha:1] set];
    NSRectFill(NSMakeRect(10, 0, 10, 5));
    [NSGraphicsContext restoreGraphicsState];
    say(@"drawn below %@, above %@, kept %@, in the buffer %d", [self at:rep x:12 y:8], [self at:rep x:12 y:1],
        [self at:rep x:3 y:2], rep.bitmapData[8 * rep.bytesPerRow + 12 * 4]);
    NSData *png = [rep representationUsingType:4 properties:@{}];
    NSBitmapImageRep *again = [NSBitmapImageRep imageRepWithData:png];
    say(@"png %d, again %ld x %ld, %@", png.length > 60, again.pixelsWide, again.pixelsHigh, [self at:again x:12 y:8]);
    NSImage *image = [[NSImage alloc] initWithSize:NSMakeSize(20, 10)];
    [image addRepresentation:rep];
    NSBitmapImageRep *tiff = [NSBitmapImageRep imageRepWithData:[image TIFFRepresentation]];
    say(@"image has %lu, as tiff %@", image.representations.count, [self at:tiff x:12 y:8]);
    Swatch *v = [[Swatch alloc] initWithFrame:NSMakeRect(5, 5, 20, 20)];
    [root addSubview:v];
    NSBitmapImageRep *cache = [v bitmapImageRepForCachingDisplayInRect:v.bounds];
    [v cacheDisplayInRect:v.bounds toBitmapImageRep:cache];
    say(@"view %ld x %ld: %@ and %@", cache.pixelsWide, cache.pixelsHigh, [self at:cache x:5 y:5], [self at:cache x:15 y:5]);
    NSImage *page = [[NSImage alloc] initWithData:[v dataWithPDFInsideRect:v.bounds]];
    NSBitmapImageRep *flat = [NSBitmapImageRep imageRepWithData:[page TIFFRepresentation]];
    say(@"pdf %.0f x %.0f, green on the left %d", page.size.width, page.size.height,
        [flat colorAtX:flat.pixelsWide / 4 y:flat.pixelsHigh / 2].redComponent < 0.2);
}
@end

// ---------------------------------------------------------------- letters: documents, saving, attributes of files
@interface Letter : NSDocument
@property (strong) NSString *text;
@end
@implementation Letter
- (NSData *)dataOfType:(NSString *)t error:(NSError **)e { say(@"data of %@", t); return [self.text dataUsingEncoding:4]; }
- (BOOL)readFromData:(NSData *)d ofType:(NSString *)t error:(NSError **)e {
    self.text = [[NSString alloc] initWithData:d encoding:4];
    return YES;
}
- (BOOL)writeSafelyToURL:(NSURL *)u ofType:(NSString *)t forSaveOperation:(NSUInteger)o error:(NSError **)e {
    BOOL ok = [super writeSafelyToURL:u ofType:t forSaveOperation:o error:e];
    say(@"written %@ %d", u.lastPathComponent, ok);
    return ok;
}
- (NSArray *)writableTypesForSaveOperation:(NSUInteger)o { return @[@"public.plain-text"]; }
- (void)write:(NSString *)t {
    [[self.undoManager prepareWithInvocationTarget:self] write:self.text];
    self.text = t;
}
@end
@interface Letters : NSObject <NSApplicationDelegate>
@property (strong) Letter *letter;
@end
@implementation Letters
- (void)state:(NSString *)when { say(@"%@: '%@' edited %d", when, self.letter.text, self.letter.isDocumentEdited); }
- (void)start {
    [[NSString stringWithFormat:@"one"] writeToFile:@"letter.txt" atomically:YES encoding:4 error:NULL];
    setxattr("letter.txt", "org.example.mark", "kept", 4, 0, 0);
    NSURL *url = [NSURL fileURLWithPath:@"letter.txt"];
    self.letter = [[Letter alloc] initWithContentsOfURL:url ofType:@"public.plain-text" error:NULL];
    NSWindowController *wc = [[NSWindowController alloc] initWithWindow:win];
    [self.letter addWindowController:wc];
    [[NSDocumentController sharedDocumentController] addDocument:self.letter];
    [self state:@"opened"];
}
- (void)applicationDidFinishLaunching:(id)n {
    [self.letter write:@"two"];
    [self performSelector:@selector(next) withObject:nil afterDelay:0.05];
}
- (void)next {
    [self state:@"changed"];
    [self.letter.undoManager undo];
    [self state:@"undone"];
    [self.letter.undoManager redo];
    [self state:@"redone"];
    [self.letter saveDocument:nil];
    [self state:@"saved"];
    char value[8] = {0};
    say(@"file has '%@', attribute %ld '%s', missing %ld",
        [NSString stringWithContentsOfFile:@"letter.txt" encoding:4 error:NULL],
        getxattr("letter.txt", "org.example.mark", value, 7, 0, 0), value, getxattr("letter.txt", "nothing", NULL, 0, 0, 0));
    [self.letter write:@"three"];
    [self performSelector:@selector(last) withObject:nil afterDelay:0.8];
}
- (void)last {
    [self state:@"changed again"];
    [win performClose:nil];
    say(@"visible %d", win.isVisible);
    [win performClose:nil];
    say(@"visible %d, file has '%@'", win.isVisible,
        [NSString stringWithContentsOfFile:@"letter.txt" encoding:4 error:NULL]);
}
@end

// ---------------------------------------------------------------- margin: a scroll view as wide as what is in it wants
@interface MarginView : NSView
@property (nonatomic) CGFloat wide;
@end
@implementation MarginView
- (NSSize)intrinsicContentSize { return NSMakeSize(self.wide, 900); }
- (void)setWide:(CGFloat)w { _wide = w; [self invalidateIntrinsicContentSize]; }
@end

static void tie(NSView *a, NSInteger x, NSView *b, NSInteger y, CGFloat c) {
    [[NSLayoutConstraint constraintWithItem:a attribute:x relatedBy:0 toItem:b attribute:y multiplier:1 constant:c] setActive:YES];
}

@interface Margin : NSObject @end
@implementation Margin {
    NSScrollView *left, *right;
    MarginView *margin;
}
- (void)start {
    left = [[NSScrollView alloc] initWithFrame:NSMakeRect(0, 0, 0, 0)];
    right = [[NSScrollView alloc] initWithFrame:NSMakeRect(0, 0, 0, 0)];
    margin = [[MarginView alloc] initWithFrame:NSMakeRect(0, 0, 0, 0)];
    for (NSView *v in @[left, right, margin]) v.translatesAutoresizingMaskIntoConstraints = NO;
    [root addSubview:left];
    [root addSubview:right];
    left.documentView = margin;
    NSView *clip = [margin superview];
    enum { Left = 1, Right, Top, Bottom, Width = 7 };
    tie(margin, Left, clip, Left, 0), tie(margin, Right, clip, Right, 0), tie(margin, Top, clip, Top, 0);
    tie(left, Width, margin, Width, 0);
    for (NSView *v in @[left, right]) tie(v, Top, root, Top, 0), tie(v, Bottom, root, Bottom, 0);
    tie(left, Left, root, Left, 0), tie(right, Left, left, Right, 1), tie(right, Right, root, Right, 0);
    margin.wide = 42;
    [self performSelector:@selector(more) withObject:nil afterDelay:0.2];
}
- (void)say {
    say(@"margin %g clip %g left %g right %g+%g", margin.frame.size.width, [margin superview].frame.size.width,
        left.frame.size.width, right.frame.origin.x, right.frame.size.width);
}
- (void)more {
    [self say];
    margin.wide = 60;                                      // later: nobody asks for a layout
    [self performSelector:@selector(say) withObject:nil afterDelay:0.2];
}
@end

// ---------------------------------------------------------------- printing: a text over pages, a view with its own pages
@interface PagesView : NSView @end
@implementation PagesView
- (BOOL)isFlipped { return YES; }
- (BOOL)knowsPageRange:(NSRange *)r { r->location = 1, r->length = 3; return YES; }
- (NSRect)rectForPage:(NSInteger)n { return NSMakeRect(0, (n - 1) * 100, 200, 100); }
- (void)drawRect:(NSRect)r {
    NSString *s = [NSString stringWithFormat:@"own %d at %g", (int)[NSPrintOperation currentOperation].currentPage, r.origin.y];
    [s drawAtPoint:NSMakePoint(10, r.origin.y + 10) withAttributes:nil];
    [[NSColor redColor] set];
    NSRectFill(NSMakeRect(0, r.origin.y + 50, 200, 50));
}
- (void)drawPageBorderWithSize:(NSSize)s { [@"border" drawAtPoint:NSMakePoint(20, s.height - 40) withAttributes:nil]; }
@end

@interface Printing : NSObject @end
@implementation Printing
- (void)start { [self performSelector:@selector(print) withObject:nil afterDelay:1.5]; }
- (void)print {
    NSString *folder = [[NSProcessInfo processInfo] arguments][2];
    NSScrollView *scroll = [[NSScrollView alloc] initWithFrame:root.bounds];
    NSTextView *text = [[NSTextView alloc] initWithFrame:NSMakeRect(0, 0, 380, 300)];
    scroll.documentView = text;
    [root addSubview:scroll];
    NSMutableString *all = [NSMutableString new];
    for (int i = 1; i <= 100; i++) [all appendFormat:@"line %d.\n", i];
    text.string = all;
    NSPrintInfo *info = [NSPrintInfo sharedPrintInfo];
    info.paperSize = NSMakeSize(595, 842);
    [[info dictionary] setObject:@YES forKey:NSPrintHeaderAndFooter];
    info.verticallyCentered = NO;
    NSPrintOperation *op = [NSPrintOperation printOperationWithView:text printInfo:info];
    op.jobTitle = @"A text";
    say(@"text %d", [op runOperation]);
    info.orientation = 1;
    say(@"turned %g %g", info.paperSize.width, info.paperSize.height);
    PagesView *pages = [[PagesView alloc] initWithFrame:NSMakeRect(0, 0, 200, 300)];
    say(@"pages %d", [[NSPrintOperation printOperationWithView:pages printInfo:info] runOperation]);
    say(@"cancelled %d", [[NSPrintOperation printOperationWithView:pages printInfo:info] runOperation]);
    NSMutableData *data = [NSMutableData data];
    NSRect box = NSMakeRect(0, 0, 300, 200);
    CGContextRef c = CGPDFContextCreate(CGDataConsumerCreateWithCFData(data), &box, nil);
    for (int i = 0; i < 2; i++) {
        CGPDFContextBeginPage(c, nil);
        CGContextSetRGBFillColor(c, 0, 0, 1, 1);
        CGContextFillRect(c, NSMakeRect(0, 0, 100 + 100 * i, 50));             // at the bottom left
        CGPDFContextEndPage(c);
    }
    CGPDFContextClose(c);
    [data writeToFile:[folder stringByAppendingString:@"/cg.pdf"] atomically:NO];
    [[text dataWithPDFInsideRect:NSMakeRect(0, 0, 200, 60)] writeToFile:[folder stringByAppendingString:@"/part.pdf"] atomically:NO];
}
@end

// ---------------------------------------------------------------- sounds: playing, stopping, their end
@interface Sounds : NSObject @property (strong) NSSound *one; @end
@implementation Sounds
- (void)start {
    NSSound *s = self.one = [NSSound soundNamed:@"Glass"];
    say(@"found %d same %d none %d", s != nil, s == [NSSound soundNamed:@"Glass"], [NSSound soundNamed:@"No such"] == nil);
    s.delegate = self;
    s.volume = 0.5;
    say(@"play %d again %d playing %d volume %g", [s play], [s play], [s isPlaying], s.volume);
    [self performSelector:@selector(middle) withObject:nil afterDelay:0.5];
    [self performSelector:@selector(later) withObject:nil afterDelay:3];
}
- (void)middle { say(@"in the middle %d", self.one.currentTime > 0.4 && self.one.currentTime < 0.7); }
- (void)later {
    self.one.loops = YES;
    [self.one play];
    [self performSelector:@selector(end) withObject:nil afterDelay:10];
}
- (void)end {
    say(@"still %d", [self.one isPlaying]);
    [self.one stop];
    NSBeep();
}
- (void)sound:(NSSound *)s didFinishPlaying:(BOOL)whole { say(@"finished %d playing %d", whole, [s isPlaying]); }
@end

// ----------------------------------------------------------------
// ---------------------------------------------------------------- layers: views with layers, layers of their own
@interface CALayer : NSObject
+ (instancetype)layer;
@property NSRect frame, bounds;
@property NSPoint position;
@property CGFloat cornerRadius, borderWidth, shadowRadius, contentsScale;
@property float opacity, shadowOpacity;
@property NSSize shadowOffset;
@property BOOL masksToBounds;
@property CGColorRef backgroundColor, borderColor, shadowColor;
@property (strong) id contents, delegate;
@property (copy) NSString *contentsGravity;
- (void)addSublayer:(CALayer *)l;
- (void)setNeedsDisplay;
- (void)setAffineTransform:(CGAffineTransform)t;
@end
@interface CATextLayer : CALayer
@property (strong) id string;
@property CGFloat fontSize;
@property CGColorRef foregroundColor;
@property (copy) NSString *alignmentMode;
@end
@interface CAGradientLayer : CALayer
@property (copy) NSArray *colors;
@end
@interface CAShapeLayer : CALayer
@property CGPathRef path;
@property CGColorRef fillColor, strokeColor;
@property CGFloat lineWidth;
@end
@interface NSView (Layers)
@property BOOL wantsLayer;
@property (strong) CALayer *layer;
@end
extern CGPathRef CGPathCreateWithEllipseInRect(NSRect r, const CGAffineTransform *m);
extern CGAffineTransform CGAffineTransformMakeRotation(CGFloat a);

@interface LayerCard : NSView @end
@implementation LayerCard
- (BOOL)wantsUpdateLayer { return YES; }
- (void)updateLayer {
    self.layer.backgroundColor = [NSColor colorWithCalibratedRed:0.9 green:0.95 blue:1 alpha:1].CGColor;
    say(@"updateLayer");
}
@end
@interface Layers : NSObject @end
@implementation Layers { CALayer *moving; }
static CGColorRef ink(double r, double g, double b, double a) { return [NSColor colorWithCalibratedRed:r green:g blue:b alpha:a].CGColor; }
- (void)press:(id)sender {
    moving.position = NSMakePoint(330, 40);
    say(@"moved to %g", moving.position.x);
}
- (void)start {
    NSView *card = [[LayerCard alloc] initWithFrame:NSMakeRect(20, 150, 170, 120)];
    say(@"layer %d", card.layer != nil);
    card.wantsLayer = YES;
    card.layer.cornerRadius = 14;
    card.layer.borderWidth = 2;
    card.layer.borderColor = ink(0.2, 0.4, 0.8, 1);
    card.layer.shadowOpacity = 0.6; card.layer.shadowRadius = 5; card.layer.shadowOffset = NSMakeSize(3, -4);
    [root addSubview:card];
    NSTextField *label = [NSTextField labelWithString:@"On a card"];
    label.frame = NSMakeRect(20, 80, 130, 20);
    [card addSubview:label];
    NSButton *b = [NSButton buttonWithTitle:@"Press" target:self action:@selector(press:)];
    b.frame = NSMakeRect(40, 20, 90, 28);
    [card addSubview:b];
    say(@"label's %d", label.layer != nil);

    NSView *clip = [[NSView alloc] initWithFrame:NSMakeRect(210, 150, 170, 120)];
    clip.wantsLayer = YES;
    clip.layer.cornerRadius = 30; clip.layer.masksToBounds = YES;
    clip.layer.backgroundColor = ink(1, 0.85, 0.4, 1);
    [root addSubview:clip];
    CAGradientLayer *shade = [CAGradientLayer layer];
    shade.frame = NSMakeRect(0, 60, 170, 60);
    shade.colors = @[(__bridge id)ink(0.8, 0.1, 0.3, 1), (__bridge id)ink(0.3, 0.1, 0.7, 1)];
    [clip.layer addSublayer:shade];
    CATextLayer *text = [CATextLayer layer];
    text.frame = NSMakeRect(0, 75, 170, 30);
    text.string = @"Text layer"; text.fontSize = 20; text.alignmentMode = @"center";
    [clip.layer addSublayer:text];
    CAShapeLayer *ring = [CAShapeLayer layer];
    ring.path = CGPathCreateWithEllipseInRect(NSMakeRect(60, 8, 44, 44), 0);
    ring.fillColor = ink(1, 1, 1, 0.8); ring.strokeColor = ink(0.8, 0.3, 0, 1); ring.lineWidth = 4;
    [clip.layer addSublayer:ring];

    NSView *host = [[NSView alloc] initWithFrame:NSMakeRect(0, 0, 400, 130)];
    host.layer = [CALayer layer];
    host.wantsLayer = YES;
    [root addSubview:host];
    moving = [CALayer layer];
    moving.frame = NSMakeRect(20, 20, 60, 40);
    moving.backgroundColor = ink(0, 0.6, 0.3, 1);
    [host.layer addSublayer:moving];
    CALayer *turned = [CALayer layer];
    turned.frame = NSMakeRect(170, 40, 60, 40);
    turned.backgroundColor = ink(0.8, 0.2, 0.2, 1); turned.opacity = 0.6;
    [turned setAffineTransform:CGAffineTransformMakeRotation(0.5)];
    [host.layer addSublayer:turned];
    CALayer *own = [CALayer layer];
    own.frame = NSMakeRect(270, 80, 100, 30);
    own.delegate = self;
    [own setNeedsDisplay];
    [host.layer addSublayer:own];
}
- (void)drawLayer:(CALayer *)l inContext:(CGContextRef)c {
    say(@"drawn %gx%g", l.bounds.size.width, l.bounds.size.height);
    CGContextSetRGBFillColor(c, 0, 0, 0.6, 1);
    CGContextFillRect(c, NSMakeRect(0, 0, 100, 30));
    CGContextSetRGBFillColor(c, 1, 1, 0, 1);
    CGContextFillRect(c, NSMakeRect(5, 5, 20, 10));
}
@end

@interface NSAlert : NSObject
@property (copy) NSString *messageText, *informativeText;
@property (strong) NSView *accessoryView;
@property BOOL showsSuppressionButton;
@property (readonly, strong) NSButton *suppressionButton;
@property (readonly, copy) NSArray *buttons;
- (NSButton *)addButtonWithTitle:(NSString *)t;
- (NSInteger)runModal;
- (void)beginSheetModalForWindow:(NSWindow *)w completionHandler:(void (^)(NSInteger))h;
@end
@interface Alerts : NSObject @end
@implementation Alerts                   /* an alert with a text field and a checkbox, then one as a sheet, then a plain one */
- (void)start { [self performSelector:@selector(ask) withObject:nil afterDelay:0.5]; }
- (void)ask {
    NSAlert *a = [NSAlert new];
    a.messageText = @"Rename the session?";
    a.informativeText = @"A new name for it, which is shown in its tab and in the title of its window.";
    [a addButtonWithTitle:@"Rename"];
    [a addButtonWithTitle:@"Cancel"];
    NSTextField *name = [[NSTextField alloc] initWithFrame:NSMakeRect(0, 0, 240, 24)];
    name.stringValue = @"";
    a.accessoryView = name;
    a.showsSuppressionButton = YES;
    a.suppressionButton.title = @"Always do this";
    NSInteger code = [a runModal];
    say(@"answered %ld name %@ always %ld", (long)code, name.stringValue, (long)a.suppressionButton.state);
    NSAlert *b = [NSAlert new];
    b.messageText = @"Close it?";
    [b addButtonWithTitle:@"Close"];
    [b addButtonWithTitle:@"Cancel"];
    b.showsSuppressionButton = YES;
    [b beginSheetModalForWindow:win completionHandler:^(NSInteger c) {
        say(@"sheet %ld", (long)c);
        NSAlert *d = [NSAlert new];
        d.messageText = @"Plain";
        [d addButtonWithTitle:@"Yes"];
        [d addButtonWithTitle:@"No"];
        say(@"plain %ld", (long)[d runModal]);
    }];
}
@end

/* ---------------------------------------------------------------- a collection view: two sections that flow, then a layout of one's own */
@interface Tile : NSCollectionViewItem @end
@implementation Tile
static int tiles;
- (void)loadView {
    tiles++;
    self.view = [[NSView alloc] initWithFrame:NSMakeRect(0, 0, 10, 10)];
    NSTextField *f = [NSTextField labelWithString:@""];
    f.frame = NSMakeRect(4, 4, 60, 18);
    [self.view addSubview:f];
    self.textField = f;
}
- (void)setSelected:(BOOL)on {
    [super setSelected:on];
    self.textField.stringValue = [self.representedObject stringByAppendingString:on ? @"*" : @""];
}
@end

@interface Ring : NSCollectionViewLayout @end
@implementation Ring
- (NSSize)collectionViewContentSize { return NSMakeSize(300, 200); }
- (NSCollectionViewLayoutAttributes *)layoutAttributesForItemAtIndexPath:(NSIndexPath *)p {
    NSCollectionViewLayoutAttributes *a = [NSCollectionViewLayoutAttributes layoutAttributesForItemWithIndexPath:p];
    a.frame = NSMakeRect(20 * p.item, 100 * p.section + 10 * p.item, 50, 40);
    a.zIndex = -p.item;
    return a;
}
- (NSArray *)layoutAttributesForElementsInRect:(NSRect)r {
    NSMutableArray *all = [NSMutableArray new];
    for (int s = 0; s < 2; s++)
        for (int i = 0; i < 3; i++) [all addObject:[self layoutAttributesForItemAtIndexPath:[NSIndexPath indexPathForItem:i inSection:s]]];
    return all;
}
@end

@interface Grid : NSObject @end
@implementation Grid { NSCollectionView *grid; NSMutableArray *words, *more; NSScrollView *scroll; }
- (NSInteger)numberOfSectionsInCollectionView:(NSCollectionView *)v { return 2; }
- (NSInteger)collectionView:(NSCollectionView *)v numberOfItemsInSection:(NSInteger)s { return s ? more.count : words.count; }
- (NSCollectionViewItem *)collectionView:(NSCollectionView *)v itemForRepresentedObjectAtIndexPath:(NSIndexPath *)p {
    NSCollectionViewItem *i = [v makeItemWithIdentifier:@"tile" forIndexPath:p];
    i.representedObject = p.section ? more[p.item] : words[p.item];
    [i view];
    i.textField.stringValue = i.representedObject;
    return i;
}
- (NSView *)collectionView:(NSCollectionView *)v viewForSupplementaryElementOfKind:(NSString *)k atIndexPath:(NSIndexPath *)p {
    NSTextField *f = (NSTextField *)[v makeSupplementaryViewOfKind:k withIdentifier:@"head" forIndexPath:p];
    f.stringValue = [NSString stringWithFormat:@"section %ld", (long)p.section];
    return f;
}
- (NSSet *)collectionView:(NSCollectionView *)v shouldSelectItemsAtIndexPaths:(NSSet *)s {
    NSMutableSet *ok = [NSMutableSet new];
    for (NSIndexPath *p in s) if (![[v itemAtIndexPath:p].representedObject isEqual:@"no"]) [ok addObject:p];
    return ok;
}
- (void)tell:(NSString *)what paths:(NSSet *)s {
    NSMutableArray *a = [NSMutableArray new];
    for (NSIndexPath *p in s) [a addObject:[NSString stringWithFormat:@"%ld.%ld", (long)p.section, (long)p.item]];
    say(@"%@ %@", what, [[a sortedArrayUsingSelector:@selector(compare:)] componentsJoinedByString:@" "]);
}
- (void)collectionView:(NSCollectionView *)v didSelectItemsAtIndexPaths:(NSSet *)s { [self tell:@"chosen" paths:s]; }
- (void)collectionView:(NSCollectionView *)v didDeselectItemsAtIndexPaths:(NSSet *)s { [self tell:@"let go" paths:s]; }
- (void)where:(NSString *)what {
    NSMutableArray *a = [NSMutableArray new];
    for (NSCollectionViewItem *i in grid.visibleItems)
        [a addObject:[NSString stringWithFormat:@"%@ %d,%d", i.textField.stringValue, (int)i.view.frame.origin.x, (int)i.view.frame.origin.y]];
    say(@"%@: %@", what, [a componentsJoinedByString:@"; "]);
}
- (void)start {
    words = [@[@"a", @"b", @"c", @"no", @"e", @"f", @"g"] mutableCopy];
    more = [NSMutableArray new];
    for (int i = 0; i < 200; i++) [more addObject:[NSString stringWithFormat:@"m%d", i]];
    scroll = [[NSScrollView alloc] initWithFrame:NSMakeRect(0, 100, 400, 200)];
    scroll.hasVerticalScroller = YES;
    grid = [[NSCollectionView alloc] initWithFrame:NSMakeRect(0, 0, 400, 200)];
    NSCollectionViewFlowLayout *flow = [NSCollectionViewFlowLayout new];
    flow.itemSize = NSMakeSize(80, 40);
    flow.sectionInset = (NSEdgeInsets){5, 10, 5, 10};
    flow.headerReferenceSize = NSMakeSize(0, 20);
    grid.collectionViewLayout = flow;
    grid.dataSource = self;
    grid.delegate = self;
    grid.selectable = YES;
    grid.allowsMultipleSelection = YES;
    [grid registerClass:[Tile class] forItemWithIdentifier:@"tile"];
    [grid registerClass:[NSTextField class] forSupplementaryViewOfKind:NSCollectionElementKindSectionHeader withIdentifier:@"head"];
    scroll.documentView = grid;
    [root addSubview:scroll];
    NSButton *b = [NSButton buttonWithTitle:@"Change" target:self action:@selector(change:)];
    b.frame = NSMakeRect(10, 10, 100, 30);
    [root addSubview:b];
    b = [NSButton buttonWithTitle:@"Ring" target:self action:@selector(ring:)];
    b.frame = NSMakeRect(120, 10, 100, 30);
    [root addSubview:b];
    b = [NSButton buttonWithTitle:@"End" target:self action:@selector(end:)];
    b.frame = NSMakeRect(230, 10, 100, 30);
    [root addSubview:b];
    [win makeFirstResponder:grid];
    [self performSelector:@selector(first) withObject:nil afterDelay:0.05];
}
- (void)first {
    [self where:@"flows"];
    say(@"content %d of %d wide", (int)grid.frame.size.height, (int)grid.frame.size.width);
    NSIndexPath *p = [grid indexPathForItemAtPoint:NSMakePoint(200, 30)];
    say(@"at 200,30: %ld.%ld, between: %d", (long)p.section, (long)p.item, [grid indexPathForItemAtPoint:NSMakePoint(5, 30)] != nil);
}
- (void)change:(id)x {
    [grid performBatchUpdates:^{
        [words removeObjectAtIndex:1];
        [words insertObject:@"new" atIndex:3];
        [grid deleteItemsAtIndexPaths:[NSSet setWithObject:[NSIndexPath indexPathForItem:1 inSection:0]]];
        [grid insertItemsAtIndexPaths:[NSSet setWithObject:[NSIndexPath indexPathForItem:3 inSection:0]]];
    } completionHandler:^(BOOL done) {
        [self where:[NSString stringWithFormat:@"changed %d", done]];
        [self tell:@"still chosen" paths:grid.selectionIndexPaths];
    }];
}
- (void)end:(id)x {
    [grid scrollToItemsAtIndexPaths:[NSSet setWithObject:[NSIndexPath indexPathForItem:199 inSection:1]] scrollPosition:4];
    [self performSelector:@selector(atEnd) withObject:nil afterDelay:0.05];
}
- (void)atEnd {
    NSCollectionViewItem *last = [grid itemAtIndexPath:[NSIndexPath indexPathForItem:199 inSection:1]];
    say(@"the end: %@, few tiles made: %d, a at the top: %d", last.textField.stringValue, tiles < 90,
        [grid itemAtIndexPath:[NSIndexPath indexPathForItem:0 inSection:0]] != nil);
}
- (void)ring:(id)x {
    grid.collectionViewLayout = [Ring new];
    [self performSelector:@selector(ringed) withObject:nil afterDelay:0.05];
}
- (void)ringed { [self where:@"ring"]; }
@end

// ---------------------------------------------------------------- settled: layouts that come to an end
@interface NSView (Layout) - (void)layout; @end
@interface Odd : NSView @end                                /* as large as no rounded number says */
@implementation Odd - (NSSize)intrinsicContentSize { return NSMakeSize(180.046875, 14.375); } @end
@interface Around : NSView { @public int laid; Odd *odd; } @end
@implementation Around
- (void)layout {
    [super layout];
    laid++;
    NSRect f = self.frame;
    f.size = odd.intrinsicContentSize;
    self.frame = f;
}
@end

@interface Settled : NSObject @end
@implementation Settled { Around *around; NSTextView *text; }
- (void)start {
    around = [[Around alloc] initWithFrame:NSMakeRect(20, 200, 10, 10)];
    around->odd = [[Odd alloc] initWithFrame:NSMakeRect(0, 0, 0, 0)];
    text = [[NSTextView alloc] initWithFrame:NSMakeRect(0, 0, 300, 20)];
    text.string = @"A text that would be happy with less room, but its place is fixed.";
    text.horizontallyResizable = text.verticallyResizable = YES;
    text.textContainer.widthTracksTextView = NO;
    text.textContainer.containerSize = NSMakeSize(290, 10000);
    [root addSubview:around];
    [around addSubview:around->odd];
    [around addSubview:text];
    around.translatesAutoresizingMaskIntoConstraints = around->odd.translatesAutoresizingMaskIntoConstraints = text.translatesAutoresizingMaskIntoConstraints = NO;
    tie(around->odd, 1, around, 1, 0), tie(around->odd, 3, around, 3, 0), tie(around->odd, 2, around, 2, 0), tie(around->odd, 4, around, 4, 0);
    tie(text, 1, around, 1, 8), tie(text, 3, around->odd, 4, 3), tie(text, 7, nil, 0, 300);
    tie(around, 1, root, 1, 20), tie(around, 3, root, 3, 50);
    [self performSelector:@selector(say) withObject:nil afterDelay:0.6];
}
- (void)say {
    int before = around->laid;
    say(@"laid out %s; around %g x %g, text %g x %g", before && before < 12 ? "a few times" : "again and again",
        around.frame.size.width, around.frame.size.height, text.frame.size.width, text.frame.size.height);
}
@end

// ---------------------------------------------------------------- company: a program in the background, which ends when this one does
@interface NSTask : NSObject
@property (copy) NSString *launchPath;
@property (copy) NSArray *arguments;
@property (readonly) int processIdentifier;
- (void)launch;
@end
@interface Company : NSObject @end
@implementation Company { NSTask *task; }
- (void)start { [self performSelector:@selector(go) withObject:nil afterDelay:0.05]; }
- (void)go {
    task = [NSTask new];
    task.launchPath = @"/bin/sleep";
    task.arguments = @[@"300"];
    [task launch];
    say(@"started %d", task.processIdentifier);
}
@end

// ---------------------------------------------------------------- what the pointer looks like, and tool tips
@interface NSCursor : NSObject
+ (NSCursor *)pointingHandCursor;
+ (NSCursor *)crosshairCursor;
+ (NSCursor *)closedHandCursor;
+ (NSCursor *)arrowCursor;
+ (NSCursor *)currentCursor;
+ (void)hide;
+ (void)unhide;
- (instancetype)initWithImage:(NSImage *)i hotSpot:(NSPoint)p;
- (NSPoint)hotSpot;
- (void)set;
- (void)push;
- (void)pop;
@end
@interface NSTextField (Pointers)
- (void)setSelectable:(BOOL)f;
@end
@interface NSView (Pointers)
- (void)addCursorRect:(NSRect)r cursor:(NSCursor *)c;
- (long)addToolTipRect:(NSRect)r owner:(id)o userData:(void *)d;
@property (copy) NSString *toolTip;
@end
@interface Spots : NSView { int asked; } @end
@implementation Spots
- (void)resetCursorRects {
    say(@"asked %d", ++asked);
    [self addCursorRect:NSMakeRect(0, 0, 50, 50) cursor:[NSCursor pointingHandCursor]];
    [self addCursorRect:NSMakeRect(50, 0, 50, 50) cursor:[NSCursor crosshairCursor]];
}
- (NSString *)view:(NSView *)v stringForToolTip:(long)tag point:(NSPoint)p userData:(void *)d {
    return [NSString stringWithFormat:@"tip %ld at %.0f,%.0f for %ld", tag, p.x, p.y, (long)d];
}
- (void)mouseMoved:(id)e { if ([self convertPoint:[e locationInWindow] fromView:nil].x > 150) [[NSCursor closedHandCursor] set]; }
@end
@interface Pointers : NSObject @end
@implementation Pointers
- (void)start {
    Spots *spots = [[Spots alloc] initWithFrame:NSMakeRect(0, 200, 200, 100)];
    [root addSubview:spots];
    [spots addToolTipRect:NSMakeRect(0, 0, 50, 50) owner:spots userData:(void *)7];
    NSTextField *text = field(150, @"editable", nil), *label = field(120, @"label", nil);
    label.editable = NO;
    [(id)label setSelectable:NO];
    label.toolTip = @"only a label";
    NSSplitView *split = [[NSSplitView alloc] initWithFrame:NSMakeRect(200, 0, 200, 100)];
    split.vertical = YES;
    [split addSubview:[[NSView alloc] initWithFrame:NSMakeRect(0, 0, 100, 100)]];
    [split addSubview:[[NSView alloc] initWithFrame:NSMakeRect(109, 0, 91, 100)]];
    [root addSubview:split];
    split.toolTip = @"two halves";
    (void)text;
    NSCursor *mine = [[NSCursor alloc] initWithImage:[[NSImage alloc] initWithSize:NSMakeSize(16, 16)] hotSpot:NSMakePoint(3, 4)];
    say(@"mine %.0f,%.0f", mine.hotSpot.x, mine.hotSpot.y);
    [mine push];
    BOOL shown = [NSCursor currentCursor] == mine;
    [mine pop];
    say(@"shown %d, then %d", shown, [NSCursor currentCursor] == [NSCursor arrowCursor]);
}
@end

// ---------------------------------------------------------------- a view that is placed before its container has a size
@interface NSStackView (Grown)
- (id)initWithFrame:(NSRect)f;
@end
@interface NSView (Grown)
- (void)setSubviews:(NSArray *)v;
@end
@interface NSDate : NSObject
+ (id)dateWithTimeIntervalSince1970:(double)t;
@end
@interface NSTimeZone : NSObject
+ (id)timeZoneWithName:(NSString *)n;
@end
@interface NSDateFormatter : NSObject
@property (copy) NSString *dateFormat;
@property (copy) NSTimeZone *timeZone;
- (NSString *)stringFromDate:(id)d;
- (void)setAMSymbol:(NSString *)s;
- (void)setPMSymbol:(NSString *)s;
- (void)setShortMonthSymbols:(NSArray *)s;
- (NSArray *)shortMonthSymbols;
- (NSArray *)shortWeekdaySymbols;
@end
@interface Grown : NSObject @end
@implementation Grown { NSView *main, *page; }
- (void)start {
    NSStackView *stack = [[NSStackView alloc] initWithFrame:NSMakeRect(0, 0, 400, 300)];
    stack.orientation = 1;
    stack.spacing = 0;
    main = [NSView new];
    [main.widthAnchor constraintEqualToConstant:400].active = YES;
    [main.heightAnchor constraintEqualToConstant:240].active = YES;
    NSView *footer = [NSView new];
    [footer.heightAnchor constraintEqualToConstant:60].active = YES;
    [stack addArrangedSubview:main];
    [stack addArrangedSubview:footer];
    page = [[NSView alloc] initWithFrame:NSMakeRect(0, 0, 400, 240)];
    [main addSubview:page];
    win.contentView = stack;
    [self performSelector:@selector(tell) withObject:nil afterDelay:0.2];
}
- (void)tell {
    say(@"main %.0f %.0f %.0f %.0f", main.frame.origin.x, main.frame.origin.y, main.frame.size.width, main.frame.size.height);
    say(@"page %.0f %.0f %.0f %.0f", page.frame.origin.x, page.frame.origin.y, page.frame.size.width, page.frame.size.height);
    NSView *a = [NSView new], *b = [NSView new], *c = [NSView new];
    page.subviews = @[a, b];
    page.subviews = @[c, a];
    say(@"%d views, in order %d, b left %d", (int)page.subviews.count, page.subviews[0] == c && page.subviews[1] == a, [b superview] == nil);
    NSDateFormatter *f = [NSDateFormatter new];
    f.timeZone = [NSTimeZone timeZoneWithName:@"UTC"];
    f.dateFormat = @"d MMM MMMM h a";
    [f setAMSymbol:@"morning"];
    [f setPMSymbol:@"evening"];
    [f setShortMonthSymbols:@[@"Jä", @"Fe", @"Mä"]];
    say(@"%@ / %@ / %d %@", [f stringFromDate:[NSDate dateWithTimeIntervalSince1970:60 * 86400]], [f stringFromDate:[NSDate dateWithTimeIntervalSince1970:72000]],
        (int)[f shortMonthSymbols].count, [f shortWeekdaySymbols][0]);
}
@end

// ---------------------------------------------------------------- shares: who gets how much room; and what a program calls its classes in archives
@interface NSObject (Shares)
- (Class)class;
- (id)performSelector:(SEL)s withObject:(id)o;
- (id)performSelector:(SEL)s;
@end
@interface NSCoder : NSObject
- (void)encodeObject:(id)o forKey:(NSString *)k;
- (id)decodeObjectForKey:(NSString *)k;
@end
@protocol NSCoding
- (void)encodeWithCoder:(NSCoder *)c;
- (id)initWithCoder:(NSCoder *)c;
@end
@interface NSView (Shares)
@property (readonly) NSLayoutYAxisAnchor *centerYAnchor;
@end
@interface NSKeyedArchiver : NSCoder
+ (NSData *)archivedDataWithRootObject:(id)o;
+ (void)setClassName:(NSString *)n forClass:(Class)c;
@end
@interface NSKeyedUnarchiver : NSCoder
+ (id)unarchiveObjectWithData:(NSData *)d;
+ (void)setClass:(Class)c forClassName:(NSString *)n;
@end
extern NSString *NSStringFromClass(Class c);
@interface NSObject (NotThere)
- (id)methodThatIsNotThere;
@end
extern long functionThatIsNotThere(void);
@protocol Places
- (int)authorizationStatus;
- (void)startUpdatingLocation;
- (void)setDelegate:(id)d;
@end
@interface Apple : NSObject <NSCoding>
@property (copy) NSString *kind;
@end
@implementation Apple
- (void)encodeWithCoder:(NSCoder *)c { [c encodeObject:self.kind forKey:@"kind"]; }
- (id)initWithCoder:(NSCoder *)c { if ((self = [super init])) self.kind = [c decodeObjectForKey:@"kind"]; return self; }
@end
@interface Pear : Apple @end
@implementation Pear @end

@interface Shares : NSObject <NSApplicationDelegate> @end
@implementation Shares {
    NSSplitView *split;
    NSView *left, *right, *row, *box;
}
- (void)start {
    split = [[NSSplitView alloc] initWithFrame:NSMakeRect(0, 0, 400, 300)];
    split.vertical = YES;
    split.dividerStyle = 2;
    left = [[NSView alloc] initWithFrame:NSMakeRect(0, 0, 60, 300)];
    right = [[NSView alloc] initWithFrame:NSMakeRect(61, 0, 339, 300)];
    [split addSubview:left];
    [split addSubview:right];
    [left.widthAnchor constraintGreaterThanOrEqualToConstant:150].active = YES;           // (more than it has)
    [root addSubview:split];
    [split.leadingAnchor constraintEqualToAnchor:root.leadingAnchor].active = YES;
    [split.trailingAnchor constraintEqualToAnchor:root.trailingAnchor].active = YES;
    [split.topAnchor constraintEqualToAnchor:root.topAnchor].active = YES;
    [split.bottomAnchor constraintEqualToAnchor:root.bottomAnchor].active = YES;
    split.translatesAutoresizingMaskIntoConstraints = NO;

    NSStackView *stack = [NSStackView stackViewWithViews:@[]];                            // a row is as high as what is in it
    stack.orientation = 1;
    stack.alignment = NSLayoutAttributeLeading;
    stack.translatesAutoresizingMaskIntoConstraints = NO;
    [right addSubview:stack];
    [stack.topAnchor constraintEqualToAnchor:right.topAnchor].active = YES;
    [stack.leadingAnchor constraintEqualToAnchor:right.leadingAnchor].active = YES;
    row = [[NSView alloc] initWithFrame:NSMakeRect(0, 0, 100, 170)];
    box = [NSView new];
    box.translatesAutoresizingMaskIntoConstraints = NO;
    [row addSubview:box];
    [box.heightAnchor constraintEqualToConstant:18].active = YES;
    [box.widthAnchor constraintEqualToConstant:50].active = YES;
    [box.centerYAnchor constraintEqualToAnchor:row.centerYAnchor].active = YES;
    [NSLayoutConstraint activateConstraints:[NSLayoutConstraint constraintsWithVisualFormat:@"V:|->=8-[box]->=8-|" options:0 metrics:nil
                                                                                       views:@{@"box": box}]];
    [NSLayoutConstraint activateConstraints:[NSLayoutConstraint constraintsWithVisualFormat:@"H:|-4-[box]->=4-|" options:0 metrics:nil
                                                                                       views:@{@"box": box}]];
    [stack addArrangedSubview:row];
    [self performSelector:@selector(tell) withObject:nil afterDelay:0.2];
}
- (void)tell {
    say(@"left %.0f right %.0f", left.frame.size.width, right.frame.size.width);
    say(@"row %.0f high, box at %.0f %.0f", row.frame.size.height, box.frame.origin.x, box.frame.origin.y);
    Apple *a = [Apple new];
    a.kind = @"Boskoop";
    [NSKeyedArchiver setClassName:@"Fruit" forClass:[Apple class]];
    NSData *d = [NSKeyedArchiver archivedDataWithRootObject:a];
    say(@"unknown: %d", [NSKeyedUnarchiver unarchiveObjectWithData:d] == nil);
    [NSKeyedUnarchiver setClass:[Pear class] forClassName:@"Fruit"];
    Apple *b = [NSKeyedUnarchiver unarchiveObjectWithData:d];
    say(@"a %@ is a %@ now", b.kind, NSStringFromClass([b class]));
    id<Places> manager = [[objc_getClass("CLLocationManager") alloc] init];
    [manager setDelegate:self];
}
- (void)locationManager:(id)m didFailWithError:(NSError *)e {
    say(@"%@ %d", e.domain, (int)e.code);
    id v = left;                                                    // (what is missing here: an app goes on without)
    say(@"missing: %d %ld", [v methodThatIsNotThere] == nil, functionThatIsNotThere());
}
- (void)locationManagerDidChangeAuthorization:(id<Places>)m { say(@"location: %d", [m authorizationStatus]); [m startUpdatingLocation]; }
@end

// ---------------------------------------------------------------- menubar: views a program draws itself in the menu bar; fields with grey words
@protocol StatusItem
@property (readonly) NSView *button;
- (void)setView:(NSView *)v;
- (void)setLength:(double)n;
@end
@protocol StatusBar
- (id<StatusItem>)statusItemWithLength:(double)n;
@end
@interface Gauge : NSView @end
@implementation Gauge {
@public
    double level;
}
- (void)drawRect:(NSRect)r { [[NSColor redColor] set]; NSRectFill(NSMakeRect(2, 2, level, 10)); }
- (void)mouseDown:(NSEvent *)e { say(@"the gauge was clicked"); }
@end
@interface Menubar : NSObject @end
@implementation Menubar {
    id<StatusItem> one, two;
    Gauge *gauge;
}
- (void)start {
    id<StatusBar> bar = [objc_getClass("NSStatusBar") performSelector:@selector(systemStatusBar)];
    one = [bar statusItemWithLength:-1];
    gauge = [[Gauge alloc] initWithFrame:NSMakeRect(0, 0, 40, 22)];
    gauge->level = 8;
    [one setLength:40];
    [one.button addSubview:gauge];
    say(@"button %.0f wide", one.button.frame.size.width);
    two = [bar statusItemWithLength:-1];
    Gauge *other = [[Gauge alloc] initWithFrame:NSMakeRect(0, 0, 30, 22)];
    other->level = 20;
    [two setView:other];
    NSTextField *f = [[NSTextField alloc] initWithFrame:NSMakeRect(20, 20, 200, 24)];
    f.placeholderString = @"Grüße 😀";
    [root addSubview:f];
    [self performSelector:@selector(more) withObject:nil afterDelay:5];
}
- (void)more { gauge->level = 30; [gauge setNeedsDisplay:YES]; }
@end

@interface Tests : NSObject @end
@implementation Tests @end

int main(int argc, const char **argv) {
    NSApplication *app = [NSApplication sharedApplication];
    char name[32] = {0};
    strncpy(name, argc > 1 ? argv[1] : "fields", 31);
    if (name[0] >= 'a') name[0] -= 32;
    win = [[NSWindow alloc] initWithContentRect:NSMakeRect(100, 100, 400, 300) styleMask:15
                                        backing:NSBackingStoreBuffered defer:NO];
    win.title = [NSString stringWithUTF8String:name];
    root = win.contentView;
    id test = [objc_getClass(name) new];
    app.delegate = test;
    NSMenu *bar = [[NSMenu alloc] initWithTitle:@""], *menu = [[NSMenu alloc] initWithTitle:@"App"];
    NSMenuItem *top = [[NSMenuItem alloc] initWithTitle:@"App" action:0 keyEquivalent:@""];
    [menu addItemWithTitle:@"About" action:@selector(about:) keyEquivalent:@"i"];
    [menu addItemWithTitle:@"Copy" action:@selector(copy:) keyEquivalent:@"c"];
    [menu addItemWithTitle:@"Paste" action:@selector(paste:) keyEquivalent:@"v"];
    [menu addItemWithTitle:@"Cut" action:@selector(cut:) keyEquivalent:@"x"];
    [menu addItemWithTitle:@"Undo" action:@selector(undo:) keyEquivalent:@"z"];
    [menu addItemWithTitle:@"Redo" action:@selector(redo:) keyEquivalent:@"Z"];
    top.submenu = menu;
    [bar addItem:top];
    app.mainMenu = bar;
    [test start];
    [win makeKeyAndOrderFront:nil];
    [app run];
    return 0;
}

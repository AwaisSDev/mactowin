// GUI tests: guitest <name> puts up a window; the GUI script of the test drives it and the output says
// what the program saw.
#include "guitest.h"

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
@interface NSURL : NSObject
+ (NSURL *)URLWithString:(NSString *)s;
@property (readonly) NSString *path, *absoluteString;
@end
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

// ----------------------------------------------------------------
@interface Tests : NSObject @end
@implementation Tests @end

extern Class objc_getClass(const char *);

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

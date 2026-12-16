/* A storyboard app: NSApplicationMain loads Main.storyboard (menu bar, app delegate, the initial
 * window controller and this program's ViewController, whose view comes from a nib with outlets,
 * an action and constraints). viewDidLoad adds an NSStackView with layout anchors and a footer
 * placed with the visual format language. Built as an arm64 macOS app. */
#import "AppKitMini.h"

@interface ViewController : NSViewController
@property (weak) IBOutlet NSTextField *heading;
@property (strong) NSStackView *list;
@property (strong) NSTextField *footer;
@property NSInteger total;
@property BOOL newestFirst;
@end

@implementation ViewController
- (void)viewDidLoad {
    [super viewDidLoad];
    self.list = [NSStackView stackViewWithViews:@[]];
    self.list.orientation = NSUserInterfaceLayoutOrientationVertical;
    self.list.alignment = NSLayoutAttributeLeading;
    self.list.spacing = 6;
    self.list.translatesAutoresizingMaskIntoConstraints = NO;
    [self.view addSubview:self.list];

    self.footer = [NSTextField labelWithString:@"Laid out by a storyboard and Auto Layout"];
    self.footer.translatesAutoresizingMaskIntoConstraints = NO;
    [self.view addSubview:self.footer];

    [NSLayoutConstraint activateConstraints:@[
        [self.list.topAnchor constraintEqualToAnchor:self.heading.bottomAnchor constant:56],
        [self.list.leadingAnchor constraintEqualToAnchor:self.view.leadingAnchor constant:24],
        [self.list.trailingAnchor constraintLessThanOrEqualToAnchor:self.view.trailingAnchor constant:-24],
    ]];
    NSDictionary *views = @{@"footer": self.footer};
    [NSLayoutConstraint activateConstraints:
        [NSLayoutConstraint constraintsWithVisualFormat:@"|-24-[footer]" options:0 metrics:nil views:views]];
    [NSLayoutConstraint activateConstraints:
        [NSLayoutConstraint constraintsWithVisualFormat:@"V:[footer]-16-|" options:0 metrics:nil views:views]];
    NSLog(@"view loaded: heading=%@", self.heading.stringValue);
}

- (IBAction)addItem:(id)sender {
    self.total += 1;
    NSTextField *row = [NSTextField labelWithString:[NSString stringWithFormat:@"Item number %ld", (long)self.total]];
    if (self.newestFirst)
        [self.list insertArrangedSubview:row atIndex:0];
    else
        [self.list addArrangedSubview:row];
    self.heading.stringValue = self.total == 1 ? @"1 item"
                                               : [NSString stringWithFormat:@"%ld items", (long)self.total];
}

- (IBAction)orderChanged:(NSPopUpButton *)sender {
    self.newestFirst = sender.indexOfSelectedItem == 1;
    NSLog(@"order: %@ (%ld)", sender.titleOfSelectedItem, (long)sender.indexOfSelectedItem);
}
@end

@interface AppDelegate : NSObject <NSApplicationDelegate>
@end

@implementation AppDelegate
- (void)applicationDidFinishLaunching:(NSNotification *)note {
    NSLog(@"%@ launched from its storyboard", [[NSProcessInfo processInfo] processName]);
}

- (BOOL)applicationShouldTerminateAfterLastWindowClosed:(NSApplication *)app {
    return YES;
}
@end

int main(int argc, const char **argv) {
    return NSApplicationMain(argc, argv);
}

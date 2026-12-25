/* The part of Apple's ExtensionKit that maclayer's Swift overlay adds to. */
#pragma once
#import <AppKit/AppKit.h>

NS_ASSUME_NONNULL_BEGIN
@interface EXHostViewController : NSViewController
@property (nullable, weak) id delegate;
@property (strong) NSView *placeholderView;
@end
NS_ASSUME_NONNULL_END

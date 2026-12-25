/* The part of Apple's AVFoundation that mactowin's Swift overlay adds to. */
#pragma once
#import <Foundation/Foundation.h>
#import <CoreMedia/CoreMedia.h>

NS_ASSUME_NONNULL_BEGIN
typedef NSString *AVMediaCharacteristic NS_EXTENSIBLE_STRING_ENUM;
typedef NSString *AVMediaType NS_EXTENSIBLE_STRING_ENUM;
typedef NS_ENUM(NSInteger, AVKeyValueStatus) {
    AVKeyValueStatusUnknown = 0, AVKeyValueStatusLoading = 1, AVKeyValueStatusLoaded = 2, AVKeyValueStatusFailed = 3, AVKeyValueStatusCancelled = 4
};
@protocol AVAsynchronousKeyValueLoading <NSObject>
- (AVKeyValueStatus)statusOfValueForKey:(NSString *)key error:(NSError * _Nullable * _Nullable)error;
- (void)loadValuesAsynchronouslyForKeys:(NSArray<NSString *> *)keys completionHandler:(nullable void (^)(void))handler;
@end
@interface AVAsset : NSObject <AVAsynchronousKeyValueLoading>
@end
@interface AVAssetTrack : NSObject <AVAsynchronousKeyValueLoading>
@end
@interface AVMetadataItem : NSObject <AVAsynchronousKeyValueLoading>
@end
NS_ASSUME_NONNULL_END

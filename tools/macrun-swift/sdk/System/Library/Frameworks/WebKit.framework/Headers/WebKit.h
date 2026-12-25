/* The part of Apple's WebKit headers mactowin's overlay needs (mactowin's Swift SDK). */
#pragma once
#include <Foundation/Foundation.h>
NS_ASSUME_NONNULL_BEGIN
@interface WKFrameInfo : NSObject
@end
@interface WKContentWorld : NSObject
@property (class, readonly) WKContentWorld *pageWorld NS_SWIFT_NAME(page);
@end
@interface WKWebsiteDataStore : NSObject
@end
@interface WKWebView : NSObject
- (void)evaluateJavaScript:(NSString *)javaScriptString inFrame:(nullable WKFrameInfo *)frame inContentWorld:(WKContentWorld *)contentWorld completionHandler:(void (^ _Nullable)(_Nullable id, NSError * _Nullable error))completionHandler NS_REFINED_FOR_SWIFT;
- (void)callAsyncJavaScript:(NSString *)functionBody arguments:(nullable NSDictionary<NSString *, id> *)arguments inFrame:(nullable WKFrameInfo *)frame inContentWorld:(WKContentWorld *)contentWorld completionHandler:(void (^ _Nullable)(_Nullable id, NSError * _Nullable error))completionHandler NS_REFINED_FOR_SWIFT;
@end
NS_ASSUME_NONNULL_END

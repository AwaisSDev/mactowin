/* The part of Apple's Security framework that maclayer's Swift overlays need: the settings of a TLS connection. */
#pragma once
#import <Foundation/Foundation.h>
#include <dispatch/dispatch.h>

NS_ASSUME_NONNULL_BEGIN
@interface OS_sec_object : NSObject
@end
@interface OS_sec_protocol_options : OS_sec_object
@end
@interface OS_sec_protocol_metadata : OS_sec_object
@end
@interface OS_sec_trust : OS_sec_object
@end
typedef OS_sec_protocol_options *sec_protocol_options_t;
typedef OS_sec_protocol_metadata *sec_protocol_metadata_t;
typedef OS_sec_trust *sec_trust_t;
typedef void (^sec_protocol_verify_complete_t)(bool);
typedef void (^sec_protocol_verify_t)(sec_protocol_metadata_t metadata, sec_trust_t trust_ref, sec_protocol_verify_complete_t complete);
void sec_protocol_options_set_tls_server_name(sec_protocol_options_t options, const char *server_name);
void sec_protocol_options_set_verify_block(sec_protocol_options_t options, sec_protocol_verify_t verify_block, dispatch_queue_t verify_block_queue);
NS_ASSUME_NONNULL_END

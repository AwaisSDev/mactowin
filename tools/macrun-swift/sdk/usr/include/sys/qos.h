/* maclayer's Swift SDK: <sys/qos.h> (quality-of-service classes, as on macOS). */
#pragma once
#define __QOS_ENUM(name, type, ...) typedef enum : type { __VA_ARGS__ } name##_t
__QOS_ENUM(qos_class, unsigned int,
    QOS_CLASS_USER_INTERACTIVE = 0x21,
    QOS_CLASS_USER_INITIATED = 0x19,
    QOS_CLASS_DEFAULT = 0x15,
    QOS_CLASS_UTILITY = 0x11,
    QOS_CLASS_BACKGROUND = 0x09,
    QOS_CLASS_UNSPECIFIED = 0x00,
);
#define QOS_MIN_RELATIVE_PRIORITY (-15)

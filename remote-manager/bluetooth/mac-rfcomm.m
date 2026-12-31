#import <Foundation/Foundation.h>
#import <IOBluetooth/IOBluetooth.h>

#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static const BluetoothRFCOMMChannelID SerialChannel = 22;

static void fail(const char *message, IOReturn status) {
    fprintf(stderr, "%s (0x%08x)\n", message, (unsigned int)status);
    exit(EXIT_FAILURE);
}

@interface Pairing : NSObject <IOBluetoothDevicePairDelegate>
@end

@implementation Pairing
- (void)devicePairingUserConfirmationRequest:(IOBluetoothDevicePair *)request
                               numericValue:(BluetoothNumericValue)number {
    fprintf(stderr, "Confirm matching Bluetooth passkey %06u (yes/no): ", number);
    fflush(stderr);
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        char response[16];
        BOOL confirmed = fgets(response, sizeof(response), stdin) &&
                         (strcmp(response, "yes\n") == 0 || strcmp(response, "yes\r\n") == 0);
        dispatch_async(dispatch_get_main_queue(), ^{
            [request replyUserConfirmation:confirmed];
        });
    });
}

- (void)devicePairingPINCodeRequest:(IOBluetoothDevicePair *)request {
    [request stop];
    fail("The device requested a legacy Bluetooth PIN", kIOReturnUnsupported);
}

- (void)devicePairingFinished:(IOBluetoothDevicePair *)request error:(IOReturn)status {
    if (status != kIOReturnSuccess || ![[request device] isPaired]) {
        fail("Bluetooth pairing did not complete", status);
    }
    fputs("Bluetooth pairing complete.\n", stderr);
    exit(EXIT_SUCCESS);
}
@end

@interface SerialTransport : NSObject <IOBluetoothRFCOMMChannelDelegate>
@property(nonatomic, strong) IOBluetoothRFCOMMChannel *channel;
- (void)readSSHInput;
@end

@implementation SerialTransport
- (void)rfcommChannelOpenComplete:(IOBluetoothRFCOMMChannel *)channel status:(IOReturn)status {
    if (status != kIOReturnSuccess) {
        fail("Could not complete the Pi Bluetooth serial connection", status);
    }
    self.channel = channel;
    [self readSSHInput];
}

- (void)rfcommChannelData:(IOBluetoothRFCOMMChannel *)channel
                     data:(void *)bytes
                   length:(size_t)length {
    const char *cursor = bytes;
    while (length > 0) {
        ssize_t written = write(STDOUT_FILENO, cursor, length);
        if (written < 0 && errno == EINTR) {
            continue;
        }
        if (written <= 0) {
            exit(EXIT_FAILURE);
        }
        cursor += written;
        length -= (size_t)written;
    }
}

- (void)rfcommChannelClosed:(IOBluetoothRFCOMMChannel *)channel {
    exit(EXIT_SUCCESS);
}

- (void)readSSHInput {
    NSFileHandle *input = [NSFileHandle fileHandleWithStandardInput];
    input.readabilityHandler = ^(NSFileHandle *handle) {
        char buffer[4096];
        ssize_t readCount = read(handle.fileDescriptor, buffer, sizeof(buffer));
        if (readCount < 0 && errno == EINTR) {
            return;
        }
        if (readCount <= 0) {
            handle.readabilityHandler = nil;
            dispatch_async(dispatch_get_main_queue(), ^{
                [self.channel setDelegate:nil];
                [self.channel closeChannel];
                exit(readCount == 0 ? EXIT_SUCCESS : EXIT_FAILURE);
            });
            return;
        }

        NSData *bytes = [NSData dataWithBytes:buffer length:(NSUInteger)readCount];
        dispatch_sync(dispatch_get_main_queue(), ^{
            UInt16 maxFrame = [self.channel getMTU];
            if (maxFrame == 0) {
                fail("Bluetooth did not report a frame size", kIOReturnNotReady);
            }
            for (NSUInteger offset = 0; offset < bytes.length; offset += maxFrame) {
                UInt16 count = (UInt16)MIN((NSUInteger)maxFrame, bytes.length - offset);
                void *frame = (void *)((const char *)bytes.bytes + offset);
                IOReturn status = [self.channel writeSync:frame length:count];
                if (status != kIOReturnSuccess) {
                    fail("Could not send Bluetooth serial data", status);
                }
            }
        });
    };
}
@end

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        const char *mode = argc > 1 ? argv[1] : "";
        if (argc == 2 && strcmp(mode, "controller-address") == 0) {
            NSString *address = [[IOBluetoothHostController defaultController] addressAsString];
            if (address.length == 0) {
                fail("No local Bluetooth address available", kIOReturnNoDevice);
            }
            puts([[address stringByReplacingOccurrencesOfString:@"-" withString:@":"]
                   uppercaseString].UTF8String);
            return EXIT_SUCCESS;
        }

        if (argc != 3 ||
            (strcmp(mode, "pair") && strcmp(mode, "paired") && strcmp(mode, "connect"))) {
            fprintf(stderr, "Usage: %s pair|paired|connect <Bluetooth address>\n", argv[0]);
            return EXIT_FAILURE;
        }

        IOBluetoothDevice *device =
            [IOBluetoothDevice deviceWithAddressString:[NSString stringWithUTF8String:argv[2]]];
        if (!device) {
            fail("Bluetooth device unavailable", kIOReturnNoDevice);
        }

        if (strcmp(mode, "paired") == 0) {
            puts([device isPaired] ? "paired" : "not paired");
            return [device isPaired] ? EXIT_SUCCESS : EXIT_FAILURE;
        }

        if (strcmp(mode, "pair") == 0) {
            if ([device isPaired]) {
                puts("Device is already paired.");
                return EXIT_SUCCESS;
            }
            Pairing *callback = [Pairing new];
            IOBluetoothDevicePair *pairing = [IOBluetoothDevicePair pairWithDevice:device];
            pairing.delegate = callback;
            IOReturn status = [pairing start];
            if (status != kIOReturnSuccess) {
                fail("Could not start Bluetooth pairing", status);
            }
            [[NSRunLoop currentRunLoop] runUntilDate:[NSDate dateWithTimeIntervalSinceNow:55]];
            [pairing stop];
            fail("Bluetooth pairing timed out", kIOReturnTimeout);
        }

        if (![device isPaired]) {
            fail("Pair with the Pi before connecting", kIOReturnNotPermitted);
        }
        signal(SIGPIPE, SIG_IGN);
        SerialTransport *transport = [SerialTransport new];
        IOBluetoothRFCOMMChannel *channel;
        IOReturn status = [device openRFCOMMChannelAsync:&channel
                                         withChannelID:SerialChannel
                                              delegate:transport];
        if (status != kIOReturnSuccess || !channel) {
            fail("Could not open the Pi Bluetooth serial port", status);
        }

        transport.channel = channel;
        [[NSRunLoop currentRunLoop] run];
        return EXIT_FAILURE;
    }
}

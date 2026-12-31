#!/usr/bin/env python3
"""Register a paired Bluetooth serial port for the existing local SSH server."""
import argparse
import os
import re
import signal
import subprocess

import dbus
import dbus.service
from dbus.mainloop.glib import DBusGMainLoop
from gi.repository import GLib

PROFILE_PATH = "/com/local/pi3b/SerialSSH"
SERIAL_PORT_UUID = "00001101-0000-1000-8000-00805f9b34fb"
CHANNEL = 22


class Rejected(dbus.DBusException):
    _dbus_error_name = "org.bluez.Error.Rejected"


class SerialSSH(dbus.service.Object):
    def __init__(self, bus, allowed_mac, loop):
        super().__init__(bus, PROFILE_PATH)
        self.bus = bus
        self.allowed_mac = allowed_mac
        self.loop = loop
        self.ssh_process = None

    @dbus.service.method("org.bluez.Profile1", in_signature="", out_signature="")
    def Release(self):
        self.loop.quit()

    @dbus.service.method("org.bluez.Profile1", in_signature="oha{sv}", out_signature="")
    def NewConnection(self, device, descriptor, properties):
        del properties
        remote = dbus.Interface(
            self.bus.get_object("org.bluez", device),
            "org.freedesktop.DBus.Properties",
        )
        if (
            str(remote.Get("org.bluez.Device1", "Address")).upper() != self.allowed_mac
            or not remote.Get("org.bluez.Device1", "Paired")
        ):
            raise Rejected("Only the paired management Mac can connect.")
        if self.ssh_process and self.ssh_process.poll() is None:
            raise Rejected("A Bluetooth SSH session is already open.")

        fd = descriptor.take()
        try:
            # Propagate a closed Bluetooth stream so the next session can connect.
            self.ssh_process = subprocess.Popen(
                ["/usr/bin/nc", "-N", "127.0.0.1", "22"],
                stdin=fd,
                stdout=fd,
                stderr=subprocess.DEVNULL,
            )
        finally:
            os.close(fd)
        print("Bluetooth SSH transport connected.", flush=True)

    @dbus.service.method("org.bluez.Profile1", in_signature="o", out_signature="")
    def RequestDisconnection(self, device):
        del device
        self.disconnect()

    def disconnect(self):
        if self.ssh_process and self.ssh_process.poll() is None:
            self.ssh_process.terminate()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mac_address", type=str.upper)
    options = parser.parse_args()
    if not re.fullmatch(r"(?:[0-9A-F]{2}:){5}[0-9A-F]{2}", options.mac_address):
        parser.error("enter the management Mac Bluetooth address")

    DBusGMainLoop(set_as_default=True)
    bus = dbus.SystemBus()
    loop = GLib.MainLoop()
    profile = SerialSSH(bus, options.mac_address, loop)
    manager = dbus.Interface(
        bus.get_object("org.bluez", "/org/bluez"), "org.bluez.ProfileManager1"
    )
    manager.RegisterProfile(
        PROFILE_PATH,
        SERIAL_PORT_UUID,
        {
            "Name": dbus.String("Pi SSH"),
            "Role": dbus.String("server"),
            "Channel": dbus.UInt16(CHANNEL),
            "RequireAuthentication": dbus.Boolean(True),
        },
    )
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, loop.quit)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, loop.quit)
    print("Bluetooth serial profile ready.", flush=True)
    try:
        loop.run()
    finally:
        profile.disconnect()
        try:
            manager.UnregisterProfile(PROFILE_PATH)
        except dbus.DBusException:
            pass


if __name__ == "__main__":
    main()

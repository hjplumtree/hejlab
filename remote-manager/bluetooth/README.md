# Bluetooth SSH

This optional transport uses RFCOMM to reach the device's existing SSH server.
The SSH host key and normal SSH authentication still apply. Pair the Mac and
device through their Bluetooth controls before using it.

1. On the Mac, build the companion with the macOS developer tools. The data
   directory below is the default. Use the custom directory instead if you
   set `REMOTE_MANAGER_DATA_DIR`.

   ```sh
   data_dir="$HOME/Library/Application Support/Hejlab Remote Manager"
   mkdir -p "$data_dir"
   clang -fobjc-arc -Wall -Wextra -framework Foundation -framework IOBluetooth \
     remote-manager/bluetooth/mac-rfcomm.m -o "$data_dir/bluetooth-rfcomm"
   "$data_dir/bluetooth-rfcomm" controller-address
   ```

2. Run the Pi companion on the paired device with the Mac Bluetooth address:

   ```sh
   python3 pi-serial-ssh.py MAC_BLUETOOTH_ADDRESS
   ```

   The Pi companion uses BlueZ, the Python D-Bus and GLib modules, and
   `/usr/bin/nc`. It accepts the selected paired Mac and forwards to the SSH
   server on `127.0.0.1:22`. Keep it running during a test.

3. In the SSH connection's edit form, enter the Pi's Bluetooth address and
   click **Check Bluetooth**. A successful test checks SSH over the RFCOMM
   proxy. The form then offers the verified Bluetooth SSH command.

Set up automatic start on the Pi only after its paired Bluetooth path has
passed a real SSH login test and is needed after restart.

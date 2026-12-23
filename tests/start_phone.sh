#!/bin/bash
# Starts an Android emulator like a Tecno Pop 3 (1 GB of memory, four cores, a 480 x 960 screen, and Android's settings
# for phones with little memory), and installs a browser on it. Then: python3 tests/phone.py <build>
#
#     tests/start_phone.sh "system-images;android-27;default;x86_64" ChromePublic.apk [memory in MB]
#
# Needs Linux with KVM, and $ANDROID_HOME with the emulator and that system image, which has to be one without Google Play
# so that its settings can be changed.
set -euo pipefail
image=$1 browser=$2 memory=${3:-1024}
export PATH="$ANDROID_HOME/platform-tools:$ANDROID_HOME/emulator:$ANDROID_HOME/cmdline-tools/latest/bin:$PATH"

if [ ! -w /dev/kvm ]; then
  sudo chmod 666 /dev/kvm
fi

# Where both programs look: by default, they don't agree when $XDG_CONFIG_HOME is set.
export ANDROID_AVD_HOME="$HOME/.android/avd"
mkdir -p "$ANDROID_AVD_HOME"
echo no | avdmanager --silent create avd --force --name small-phone --package "$image"
config=$ANDROID_AVD_HOME/small-phone.avd/config.ini
for setting in hw.ramSize="$memory" hw.cpu.ncore=4 hw.lcd.width=480 hw.lcd.height=960 hw.lcd.density=240 \
  hw.keyboard=no hw.sdCard=no disk.dataPartition.size=4G; do
  sed -i "/^${setting%%=*}=/d" "$config"
  echo "$setting" >> "$config"
done

# Newer emulators give Android more memory than asked, unless the phone is said to have little.
options=(-avd small-phone -memory "$memory" -cores 4 -no-window -no-audio -no-boot-anim -no-snapshot -gpu swiftshader_indirect)
if [[ $memory -le 1024 && $(emulator -help 2>&1 || true) == *-lowram* ]]; then
  options+=(-lowram)
fi
nohup emulator "${options[@]}" > emulator.log 2>&1 &
emulator=$!

booted() {
  for _ in $(seq 120); do
    if [ "$(timeout 10 adb shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" = 1 ]; then return; fi
    if ! kill -0 $emulator; then break; fi
    sleep 2
  done
  cat emulator.log
  echo "::error::The phone didn't start"
  exit 1
}

booted
adb root
sleep 2
adb wait-for-device
if [[ $memory -le 1024 && $(adb shell getprop ro.config.low_ram) != true ]]; then
  # Android reads this when its own processes start, so start those again.
  adb shell "setprop ro.config.low_ram true; setprop sys.boot_completed 0; stop; sleep 2; start"
  booted
fi
# No animations, and the screen stays on.
adb shell "settings put global window_animation_scale 0; settings put global transition_animation_scale 0;
  settings put global animator_duration_scale 0; svc power stayon true; input keyevent 82" || true
adb install -r "$browser"
adb shell "dumpsys meminfo | tail -12; cat /proc/meminfo | head -3; cat /proc/swaps; getprop ro.config.low_ram"

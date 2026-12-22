#!/usr/bin/env bash
# Cross-compile sherpa-ncnn for ARMv7 hard-float (linux-gnueabihf).
#
# Designed to run inside GitHub Actions (ubuntu-latest) but kept in a plain
# repo script — NOT in .github/workflows — so that iterating on build errors
# only requires repo-scoped push permissions, never workflow-scoped ones.
#
# Inputs via environment:
#   SHERPA_NCNN_REF   git ref of k2-fsa/sherpa-ncnn to build (default: master)
#   BEAM_PATHS        num_active_paths patched into the CLI (default: 8)
#
# Output: sherpa-ncnn/build-arm-linux-gnueabihf/install/  (stripped binaries)

set -ex

REF="${SHERPA_NCNN_REF:-master}"
BEAM="${BEAM_PATHS:-8}"

# ---- 1. toolchain ------------------------------------------------------
if [ ! -x "$GITHUB_WORKSPACE/toolchain/bin/arm-linux-gnueabihf-gcc" ]; then
  git clone --depth 1 https://huggingface.co/csukuangfj/arm-linux-gcc toolchain-src
  mkdir -p "$GITHUB_WORKSPACE/toolchain"
  tar xf toolchain-src/gcc-arm-8.3-2019.03-x86_64-arm-linux-gnueabihf.tar.xz \
    --strip-components 1 -C "$GITHUB_WORKSPACE/toolchain"
fi
export PATH="$GITHUB_WORKSPACE/toolchain/bin:$PATH"
arm-linux-gnueabihf-gcc --version

# ---- 2. source ---------------------------------------------------------
if [ ! -d sherpa-ncnn ]; then
  git clone --depth 1 --branch "$REF" https://github.com/k2-fsa/sherpa-ncnn
fi
cd sherpa-ncnn

# The stock CLI exposes hotwords_file/score but not num_active_paths.
# Hotword biasing needs a wider beam (validated: beam 4 prunes hotword
# paths before the boost can help; beam 8 works). Patch it in.
sed -i "s|config.feat_config.sampling_rate = expected_sampling_rate;|config.decoder_config.num_active_paths = ${BEAM};\n  config.feat_config.sampling_rate = expected_sampling_rate;|" \
  sherpa-ncnn/csrc/sherpa-ncnn.cc
grep -n "num_active_paths" sherpa-ncnn/csrc/sherpa-ncnn.cc \
  || { echo "BEAM PATCH DID NOT APPLY"; exit 1; }

# ---- 3. alsa (for the optional sherpa-ncnn-alsa binary) ----------------
dir=build-arm-linux-gnueabihf
mkdir -p $dir
cd $dir
if [ ! -f alsa-lib/src/.libs/libasound.so ]; then
  git clone --depth 1 --branch v1.2.12 https://github.com/alsa-project/alsa-lib
  pushd alsa-lib
  CC=arm-linux-gnueabihf-gcc ./gitcompile --host=arm-linux-gnueabihf
  popd
fi
export CPLUS_INCLUDE_PATH=$PWD/alsa-lib/include:$CPLUS_INCLUDE_PATH
export SHERPA_NCNN_ALSA_LIB_DIR=$PWD/alsa-lib/src/.libs

# ---- 4. build ----------------------------------------------------------
# NCNN_SIMPLEOMP=ON: use ncnn's bundled minimal OpenMP runtime instead of
# libgomp, because a fully static link cannot pull in the shared libgomp.
# Static linking keeps the binaries independent of the exact glibc version
# on the target board.
cmake \
  -DCMAKE_INSTALL_PREFIX=./install \
  -DCMAKE_BUILD_TYPE=Release \
  -DBUILD_SHARED_LIBS=OFF \
  -DSHERPA_NCNN_ENABLE_PYTHON=OFF \
  -DSHERPA_NCNN_ENABLE_PORTAUDIO=OFF \
  -DSHERPA_NCNN_ENABLE_JNI=OFF \
  -DSHERPA_NCNN_ENABLE_BINARY=ON \
  -DSHERPA_NCNN_ENABLE_TEST=OFF \
  -DNCNN_SIMPLEOMP=ON \
  -DCMAKE_EXE_LINKER_FLAGS=-static \
  -DCMAKE_TOOLCHAIN_FILE=../toolchains/arm-linux-gnueabihf.toolchain.cmake \
  ..
make -j"$(nproc)"
make install/strip
ls -la install/bin/
file install/bin/* || true

# ---- 5. qemu smoke (best effort — the real smoke test is on the board) --
sudo apt-get update -qq || true
sudo apt-get install -y qemu-user-static || true
if command -v qemu-arm-static >/dev/null; then
  qemu-arm-static install/bin/sherpa-ncnn 2>&1 | head -4 || true
else
  echo "qemu unavailable, skipping smoke test"
fi

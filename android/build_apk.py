import os, subprocess, shutil, zipfile

SDK_ROOT = r'C:\Users\computer\AppData\Local\Android\Sdk'
BUILD_TOOLS = os.path.join(SDK_ROOT, 'build-tools', '34.0.0')
ANDROID_JAR = os.path.join(SDK_ROOT, 'platforms', 'android-34', 'android.jar')
AAPT2 = os.path.join(BUILD_TOOLS, 'aapt2.exe')
D8 = os.path.join(BUILD_TOOLS, 'd8.bat')
ZIPALIGN = os.path.join(BUILD_TOOLS, 'zipalign.exe')
APKSIGNER = os.path.join(BUILD_TOOLS, 'apksigner.bat')

PROJECT_DIR = r'F:\vibetunes-android'
RES_DIR = os.path.join(PROJECT_DIR, 'res')
MANIFEST = os.path.join(PROJECT_DIR, 'AndroidManifest.xml')
ASSETS_DIR = os.path.join(PROJECT_DIR, 'assets')
BUILD_DIR = os.path.join(PROJECT_DIR, 'build')
GEN_DIR = os.path.join(BUILD_DIR, 'gen')
OBJ_DIR = os.path.join(BUILD_DIR, 'obj')
BIN_DIR = os.path.join(BUILD_DIR, 'bin')
KEYSTORE = os.path.join(PROJECT_DIR, 'debug.keystore')

for d in [GEN_DIR, OBJ_DIR, BIN_DIR]:
    if os.path.exists(d):
        shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d, exist_ok=True)

print("=== STEP 1: AAPT2 Compile Resources ===")
compiled_res_zip = os.path.join(BUILD_DIR, 'compiled_res.zip')
cmd_compile = [
    AAPT2, 'compile',
    '--dir', RES_DIR,
    '-o', compiled_res_zip
]
subprocess.run(cmd_compile, check=True)
print("Compiled resources successfully.")

print("=== STEP 2: AAPT2 Link ===")
unaligned_res_apk = os.path.join(BUILD_DIR, 'app-res.apk')
cmd_link = [
    AAPT2, 'link',
    '-I', ANDROID_JAR,
    '--manifest', MANIFEST,
    '-o', unaligned_res_apk,
    '--java', GEN_DIR,
    '--auto-add-overlay',
    compiled_res_zip
]
subprocess.run(cmd_link, check=True)
print("Linked resources and generated R.java successfully.")

print("=== STEP 3: Java Compile (javac --release 17 -parameters) ===")
java_files = []
for root, _, files in os.walk(os.path.join(PROJECT_DIR, 'src')):
    for f in files:
        if f.endswith('.java'):
            java_files.append(os.path.join(root, f))
for root, _, files in os.walk(GEN_DIR):
    for f in files:
        if f.endswith('.java'):
            java_files.append(os.path.join(root, f))

cmd_javac = [
    'javac',
    '--release', '17',
    '-parameters',
    '-cp', ANDROID_JAR,
    '-d', OBJ_DIR
] + java_files
subprocess.run(cmd_javac, check=True)
print(f"Compiled {len(java_files)} Java source files successfully.")

print("=== STEP 4: D8 Dexing ===")
class_files = []
for root, _, files in os.walk(OBJ_DIR):
    for f in files:
        if f.endswith('.class'):
            class_files.append(os.path.join(root, f))

cmd_d8 = [
    D8,
    '--min-api', '24',
    '--output', BIN_DIR,
    '--lib', ANDROID_JAR
] + class_files
subprocess.run(cmd_d8, shell=True, check=True)
print(f"Generated classes.dex from {len(class_files)} class files successfully.")

print("=== STEP 5: Assemble APK (Add classes.dex & assets) ===")
unaligned_apk = os.path.join(BIN_DIR, 'vibetunes-unaligned.apk')
shutil.copyfile(unaligned_res_apk, unaligned_apk)

with zipfile.ZipFile(unaligned_apk, 'a') as z:
    dex_path = os.path.join(BIN_DIR, 'classes.dex')
    z.write(dex_path, 'classes.dex')
    for root, _, files in os.walk(ASSETS_DIR):
        for f in files:
            full_path = os.path.join(root, f)
            arc_name = os.path.relpath(full_path, PROJECT_DIR).replace('\\', '/')
            z.write(full_path, arc_name)
print("Added classes.dex and web assets into unaligned APK.")

print("=== STEP 6: Zipalign APK ===")
aligned_apk = os.path.join(BIN_DIR, 'vibetunes-aligned.apk')
if os.path.exists(aligned_apk):
    os.remove(aligned_apk)

cmd_zipalign = [
    ZIPALIGN, '-p', '-f', '4',
    unaligned_apk,
    aligned_apk
]
subprocess.run(cmd_zipalign, check=True)
print("Zipalign completed successfully.")

print("=== STEP 7: Sign APK with apksigner ===")
final_apk = os.path.join(PROJECT_DIR, 'vibetunes.apk')
if os.path.exists(final_apk):
    os.remove(final_apk)

cmd_sign = [
    APKSIGNER, 'sign',
    '--ks', KEYSTORE,
    '--ks-key-alias', 'androiddebugkey',
    '--ks-pass', 'pass:android',
    '--key-pass', 'pass:android',
    '--out', final_apk,
    aligned_apk
]
subprocess.run(cmd_sign, shell=True, check=True)
print(f"SUCCESS: Final signed APK built at {final_apk}")

# Verify signature
cmd_verify = [APKSIGNER, 'verify', '--verbose', final_apk]
subprocess.run(cmd_verify, shell=True, check=True)
print("APK signature verification passed!")

# Copy final APK to local Flask static and Vercel public directories.
dest_static_apk = r'F:\jiosaavn-test\static\vibetunes.apk'
dest_public_apk = r'F:\jiosaavn-test\public\static\vibetunes.apk'
for destination in (dest_static_apk, dest_public_apk):
    os.makedirs(os.path.dirname(destination), exist_ok=True)
    shutil.copyfile(final_apk, destination)
    print(f"Copied final APK to {destination} (Size: {os.path.getsize(destination)} bytes)")

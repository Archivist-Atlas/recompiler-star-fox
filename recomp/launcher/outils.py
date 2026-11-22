#!/usr/bin/env python3
"""Télécharge les outils de construction fournis avec le paquet, depuis leurs sources officielles, et vérifie leur
empreinte SHA-256 (publiée par python.org, PyPI et GitHub) : rien d'autre à installer pour le joueur.

  python outils.py [--dest <dossier>] [--garder-archives] [--complet]

GCC et glslang sont réduits aux fichiers que la construction utilise (voir GARDER_GCC), sauf avec --complet.

Résultat (par défaut recomp/outils/) :
  python/     Python 3.13 embarquable, avec zstandard et lz4 (lecture de la copie, extraction des shaders)
  gcc/        GCC 16.2 (WinLibs, UCRT, threads POSIX) : compile le C++ généré, le runtime et le launcher
  glslang/    glslang 16.6 : traduit les shaders GLSL en SPIR-V
  sdl3/       SDL 3.4 (SDL3.dll seule) : manettes PlayStation, Switch Pro et Joy-Con, pour le jeu et le launcher
  fsr/        FSR d'AMD (FidelityFX SDK 2.4.0) : les deux bibliothèques signées que le jeu charge (runtime/os/fsr.cpp)
  dlss/       DLSS de NVIDIA (SDK 310.9.16) : nvngx_dlss.dll, que le pilote NVIDIA charge pour le jeu (runtime/os/dlss.cpp)
  LISEZMOI.txt   versions, sources et licences
"""
import argparse
import hashlib
import os
import shutil
import sys
import tarfile
import urllib.request
import zipfile

LANCEUR = os.path.dirname(os.path.abspath(__file__))
RECOMP = os.path.dirname(LANCEUR)

OUTILS = [
    {"nom": "python", "version": "3.13.17",
     "url": "https://www.python.org/ftp/python/3.13.17/python-3.13.17-embed-amd64.zip",
     "sha256": "9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38", "dest": "python", "racine": False,
     "licence": "Python Software Foundation License"},
    {"nom": "zstandard", "version": "0.25.0",
     "url": "https://files.pythonhosted.org/packages/d9/82/b9c06c870f3bd8767c201f1edbdf9e8dc34be5b0fbc5682c4f80fe948475/"
            "zstandard-0.25.0-cp313-cp313-win_amd64.whl",
     "sha256": "1f830a0dac88719af0ae43b8b2d6aef487d437036468ef3c2ea59c51f9d55fd5", "dest": "python/Lib/site-packages",
     "racine": False, "licence": "BSD"},
    {"nom": "lz4", "version": "4.4.5",
     "url": "https://files.pythonhosted.org/packages/18/e0/f06028aea741bbecb2a7e9648f4643235279a770c7ffaf70bd4860c73661/"
            "lz4-4.4.5-cp313-cp313-win_amd64.whl",
     "sha256": "da68497f78953017deb20edff0dba95641cc86e7423dfadf7c0264e1ac60dc22", "dest": "python/Lib/site-packages",
     "racine": False, "licence": "BSD"},
    # désassembleur utilisé par le recompilateur (a64/codegen.py) ; version exacte du code validé
    {"nom": "capstone", "version": "5.0.7",
     "url": "https://files.pythonhosted.org/packages/70/39/2138d890a8e827636b9de9924fbc8527fe83e38b6d26605b30ac55e30ebe/"
            "capstone-5.0.7-py3-none-win_amd64.whl",
     "sha256": "4ab8bcb7da8f221ff45926ca168ca33e76f7237d06fbf3c10780002faa2670e1", "dest": "python/Lib/site-packages",
     "racine": False, "licence": "BSD-3-Clause"},
    # Même version de WinLibs que jusqu'à la 1.0.2, dans sa variante avec LLVM : GCC 16.2.0 inchangé, plus Clang 23.1.3,
    # qui compile le code généré (≈ 180 Mo de mémoire par lot au lieu de ≈ 1,3 Go avec g++ : voir build.py).
    {"nom": "gcc", "version": "16.2.0 + Clang 23.1.3 (WinLibs, MinGW-w64 14.0.0 UCRT, r3)",
     "url": "https://github.com/brechtsanders/winlibs_mingw/releases/download/16.2.0posix-23.1.3-14.0.0-ucrt-r3/"
            "winlibs-x86_64-posix-seh-gcc-16.2.0-llvm-23.1.3-mingw-w64ucrt-14.0.0-r3.zip",
     "sha256": "1f04e482797dc5f71fe2875cf2b743bfb9f5fd1de0955fdd3118438c0432ba5f", "dest": "gcc", "racine": True,
     # Archive des versions 1.0.0 à 1.0.2 (g++ seul) : gardée telle quelle chez un joueur qui met à jour. Ses objets
     # compilés par g++ restent valables (build.py : mêmes drapeaux, mêmes empreintes) ; la remplacer ferait passer le
     # code généré à clang, donc tout recompiler. preparer.py installe l'archive actuelle (--niveau) seulement quand
     # il n'y a pas d'objets à garder.
     "acceptes": ("3c69305081e4a647144339a936244fcf7d3d9e558319e1ad7be2cd2886d4b6a1",),
     "licence": "GPL v3 avec exception de bibliothèque d'exécution GCC ; LLVM : Apache 2.0 avec exceptions LLVM ; "
                "MinGW-w64 : licences libres (ZPL, MIT…) ; Z3 : MIT"},
    # Manettes PlayStation (DualShock 4, DualSense), Switch Pro et Joy-Con : SDL3.dll, chargée à l'exécution par le jeu
    # (runtime/os/input.cpp) et par le launcher (page Contrôles). Ajoutée après la 1.0.3 : le jeu la cherchait déjà
    # mais elle n'était pas fournie (seules les manettes Xbox marchaient, par XInput). Une mise à jour l'installe
    # (maj.py relance outils.py).
    {"nom": "sdl3", "version": "3.4.20",
     "url": "https://github.com/libsdl-org/SDL/releases/download/release-3.4.20/SDL3-3.4.20-win32-x64.zip",
     "sha256": "368bed8b24e44ad9ea372990814f2343fcfb9e468abb7f8f4a3bc146c7304752", "dest": "sdl3", "racine": False,
     "temoin": "SDL3.dll",   # fichier dont l'absence dit que l'outil est à réinstaller (preparer.outils_manquants)
     "licence": "zlib"},
    # Mises à l'échelle (1.1.0), livrées avec le paquet comme dans un jeu du commerce (décision de SerenityG4K) : un
    # fichier chacune, pris tel quel dans le dépôt officiel de son éditeur ("fichier" : pas une archive). Aucune n'est
    # sous GPL : licences dans LICENCES/ (MIT pour ces fichiers d'AMD, licence des SDK RTX pour NVIDIA).
    {"nom": "fsr-loader", "version": "FidelityFX SDK 2.4.0 (amd_fidelityfx_loader_vk.dll)", "fichier": True,
     "url": "https://raw.githubusercontent.com/GPUOpen-LibrariesAndSDKs/FidelityFX-SDK/v2.4.0/Kits/FidelityFX/signedbin/"
            "amd_fidelityfx_loader_vk.dll",
     "sha256": "38a56a01fb3565c0757d9f5c1e4e69de4b65e5f2e5769b323b200dc1f142bab9", "dest": "fsr", "racine": False,
     "licence": "MIT (AMD), voir LICENCES/AMD-FidelityFX-SDK-LICENSE.txt"},
    {"nom": "fsr-upscaler", "version": "FidelityFX SDK 2.4.0 (amd_fidelityfx_upscaler_vk.dll : FSR 4.1.2 et FSR 3.1.6)",
     "fichier": True,
     "url": "https://raw.githubusercontent.com/GPUOpen-LibrariesAndSDKs/FidelityFX-SDK/v2.4.0/Kits/FidelityFX/signedbin/"
            "amd_fidelityfx_upscaler_vk.dll",
     "sha256": "4a7e895af6e0b615d40a84d59eb8c2b1054ad91cdd0c739567940270d51bdab7", "dest": "fsr", "racine": False,
     "licence": "MIT (AMD), voir LICENCES/AMD-FidelityFX-SDK-LICENSE.txt"},
    {"nom": "dlss", "version": "DLSS SDK 310.9.16 (nvngx_dlss.dll)", "fichier": True,
     "url": "https://raw.githubusercontent.com/NVIDIA/DLSS/v310.9.16/lib/Windows_x86_64/rel/nvngx_dlss.dll",
     "sha256": "d00b5b0ab29c3ca101b70c3a5ecb3a01b7ef33766a3383a28a18623083e6123e", "dest": "dlss", "racine": False,
     "licence": "propriétaire (NVIDIA RTX SDKs License), voir LICENCES/NVIDIA-DLSS-SDK-LICENSE.txt"},
    {"nom": "glslang", "version": "16.6.0",
     "url": "https://github.com/KhronosGroup/glslang/releases/download/16.6.0/glslang-16.6.0-windows-x86_64-release.zip",
     "sha256": "82bf434e69b9bb4829de7e2b4bc2c5e7a7861e53d66cf75e5cc70f5f694a8d9b", "dest": "glslang", "racine": False,
     "licence": "BSD-3-Clause, Apache-2.0 et autres licences libres (voir le dépôt KhronosGroup/glslang)"},
]


# Linux (AppImage du Steam Deck, paquet_linux.py) : Python autonome (python-build-standalone : celui de python.org n'a
# pas de version embarquable pour Linux), les mêmes modules en roues manylinux, zig (clang et la bibliothèque C++ de
# LLVM, avec les en-têtes de la glibc : un seul compilateur pour le code généré, le runtime et l'édition de liens) et
# glslang. SDL3 (en-têtes et libSDL3.so) vient de la racine système de construction (Steam Runtime « sniper ») et est
# posée par paquet_linux.py. DLSS : libnvidia-ngx-dlss.so du même SDK. Pas de FSR ni de GCC.
_PBS = "https://github.com/astral-sh/python-build-standalone/releases/download/20261026/"
_PYPI = "https://files.pythonhosted.org/packages/"
_SP = "python/lib/python3.13/site-packages"
OUTILS_LINUX = [
    {"nom": "python", "version": "3.13.18 (python-build-standalone 20261026)",
     "url": _PBS + "cpython-3.13.18%2B20261026-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz",
     "sha256": "df15fe60d3ff55bf9dcf25824b5572756bb8816ff93865a273d3301d7066a8b7", "dest": "python", "racine": True,
     "licence": "Python Software Foundation License (et licences des bibliothèques incluses, voir python-build-standalone)"},
    {"nom": "zstandard", "version": "0.25.0",
     "url": _PYPI + "63/4b/e3678b4e776db00f9f7b2fe58e547e8928ef32727d7a1ff01dea010f3f13/"
            "zstandard-0.25.0-cp313-cp313-manylinux2014_x86_64.manylinux_2_17_x86_64.whl",
     "sha256": "8e735494da3db08694d26480f1493ad2cf86e99bdd53e8e9771b2752a5c0246a", "dest": _SP, "racine": False,
     "licence": "BSD"},
    {"nom": "lz4", "version": "4.4.5",
     "url": _PYPI + "d2/fb/ba9256c48266a09012ed1d9b0253b9aa4fe9cdff094f8febf5b26a4aa2a2/"
            "lz4-4.4.5-cp313-cp313-manylinux2014_x86_64.manylinux_2_17_x86_64.manylinux_2_28_x86_64.whl",
     "sha256": "451039b609b9a88a934800b5fc6ee401c89ad9c175abf2f4d9f8b2e4ef1afc64", "dest": _SP, "racine": False,
     "licence": "BSD"},
    {"nom": "capstone", "version": "5.0.7",
     "url": _PYPI + "15/3e/3a4f45dd4eda6fc8051f76bf3ed50ead6040d827000371211fbaaf057625/"
            "capstone-5.0.7-py3-none-manylinux_2_17_x86_64.manylinux2014_x86_64.whl",
     "sha256": "b809a9654844ce0d35099121a851ddd2ab2689df1ff6687037babcedcaae6391", "dest": _SP, "racine": False,
     "licence": "BSD-3-Clause"},
    {"nom": "zig", "version": "0.17.1",
     "url": "https://ziglang.org/download/0.17.1/zig-x86_64-linux-0.17.1.tar.xz",
     "sha256": "3581863e3cbcfd0fce0efc682ce7e9e93da96668a977791d356a26d2a7e9b17a", "dest": "zig", "racine": True,
     "licence": "MIT (zig) ; LLVM : Apache 2.0 avec exceptions LLVM ; glibc et musl : LGPL et MIT (en-têtes)"},
    {"nom": "glslang", "version": "16.6.0",
     "url": "https://github.com/KhronosGroup/glslang/releases/download/16.6.0/glslang-16.6.0-linux-x86_64-release.zip",
     "sha256": "a3fc4f083b1793eb53e55fa3577ac9649ffbe0340715e30d116290fb5382393f", "dest": "glslang", "racine": False,
     "licence": "BSD-3-Clause, Apache-2.0 et autres licences libres (voir le dépôt KhronosGroup/glslang)"},
    # DLSS (PC Linux avec carte NVIDIA RTX ; le pilote charge ce fichier, runtime/os/dlss.cpp) : même SDK que nvngx_dlss.dll
    {"nom": "dlss", "version": "DLSS SDK 310.9.16 (libnvidia-ngx-dlss.so)", "fichier": True,
     "url": "https://raw.githubusercontent.com/NVIDIA/DLSS/v310.9.16/lib/Linux_x86_64/rel/libnvidia-ngx-dlss.so.310.9.16",
     "sha256": "30982c937afed85c96b8d313323de9a650a2eec6de1bb0f714b21750f4ce98f6", "dest": "dlss", "racine": False,
     "licence": "propriétaire (NVIDIA RTX SDKs License), voir LICENCES/NVIDIA-DLSS-SDK-LICENSE.txt"},
]
if sys.platform.startswith("linux"):
    OUTILS = OUTILS_LINUX


# ------------------------------------------------------------------------------------------ allègement
# Fichiers de GCC et de glslang que la construction du jeu utilise vraiment. Liste établie par trace (2026-11-10) :
# vraies commandes de build.py, fullbuild.py et link.py avec le GCC fourni seul dans le PATH, en relevant les
# programmes appelés (-v), les en-têtes lus (-MD), les entrées de l'éditeur de liens (-Wl,--trace), la commande de
# windres (qui appelle « gcc -E », donc cc1), puis les DLL importées par ces programmes. Les en-têtes et les
# bibliothèques C/C++ (MinGW-w64, libstdc++, libgcc) sont gardés en entier. Tout le reste de WinLibs (Fortran,
# Objective-C, LTO, gdb et son Python, CMake, Doxygen, Cppcheck, ctags, premake, nasm, yasm, ccache, gcov,
# documentation…) ne sert pas et n'est pas distribué. `--complet` garde tout (développement : gdb…).
_LIBEXEC = "libexec/gcc/x86_64-w64-mingw32/16.2.0/"
_LIBGCC = "lib/gcc/x86_64-w64-mingw32/16.2.0/"
GARDER_GCC = {
    "fichiers": {
        "version_info.txt", "mingwvars.bat",
        # pilotes (windres appelle gcc -E) et DLL qu'ils importent
        "bin/g++.exe", "bin/gcc.exe", "bin/windres.exe",
        "bin/libiconv-2.dll", "bin/libintl-8.dll", "bin/libwinpthread-1.dll", "bin/libzstd.dll", "bin/zlib1.dll",
        # compilateurs, éditeur de liens de GCC, greffon LTO (passé à collect2 par défaut) et leurs DLL
        _LIBEXEC + "cc1.exe", _LIBEXEC + "cc1plus.exe", _LIBEXEC + "collect2.exe", _LIBEXEC + "lto-wrapper.exe",
        _LIBEXEC + "liblto_plugin.dll", _LIBEXEC + "libgcc_s_seh-1.dll", _LIBEXEC + "libgmp-10.dll",
        _LIBEXEC + "libiconv-2.dll", _LIBEXEC + "libisl-23.dll", _LIBEXEC + "libmpc-3.dll", _LIBEXEC + "libmpfr-6.dll",
        _LIBEXEC + "libwinpthread-1.dll", _LIBEXEC + "libzstd.dll", _LIBEXEC + "zlib1.dll",
        # assembleur et éditeur de liens (binutils) et leurs DLL
        "x86_64-w64-mingw32/bin/as.exe", "x86_64-w64-mingw32/bin/ld.exe",
        "x86_64-w64-mingw32/bin/libiconv-2.dll", "x86_64-w64-mingw32/bin/libintl-8.dll",
        "x86_64-w64-mingw32/bin/libwinpthread-1.dll", "x86_64-w64-mingw32/bin/libzstd.dll",
        "x86_64-w64-mingw32/bin/zlib1.dll",
        # objets de démarrage et bibliothèques de GCC
        _LIBGCC + "crtbegin.o", _LIBGCC + "crtend.o", _LIBGCC + "crtfastmath.o", _LIBGCC + "libgcc.a",
        _LIBGCC + "libgcc_eh.a", _LIBGCC + "libgcov.a",
        # bibliothèques C++ et d'exécution de GCC (lib/)
        "lib/libstdc++.a", "lib/libstdc++.dll.a", "lib/libstdc++exp.a", "lib/libstdc++fs.a", "lib/libsupc++.a",
        "lib/libstdc++.modules.json", "lib/libatomic.a", "lib/libatomic.dll.a", "lib/libatomic_asneeded.a",
        "lib/libgcc_s.a", "lib/libssp.a", "lib/libssp.dll.a", "lib/libssp_nonshared.a", "lib/libquadmath.a",
        "lib/libquadmath.dll.a", "lib/libgomp.a", "lib/libgomp.dll.a", "lib/libgomp.spec", "lib/libmangle.a",
        # Clang (code généré) : clang++.exe et la fermeture de ses DLL importées (relevé du 2026-11-11, objdump -p)
        "bin/clang++.exe", "bin/libLLVMAArch64AsmParser.dll", "bin/libLLVMAArch64CodeGen.dll",
        "bin/libLLVMAArch64Desc.dll", "bin/libLLVMAArch64Info.dll", "bin/libLLVMAArch64Utils.dll",
        "bin/libLLVMABI.dll", "bin/libLLVMAMDGPUAsmParser.dll", "bin/libLLVMAMDGPUCodeGen.dll",
        "bin/libLLVMAMDGPUDesc.dll", "bin/libLLVMAMDGPUInfo.dll", "bin/libLLVMAMDGPUUtils.dll",
        "bin/libLLVMARMAsmParser.dll", "bin/libLLVMARMCodeGen.dll", "bin/libLLVMARMDesc.dll",
        "bin/libLLVMARMInfo.dll", "bin/libLLVMARMUtils.dll", "bin/libLLVMAggressiveInstCombine.dll",
        "bin/libLLVMAnalysis.dll", "bin/libLLVMAsmParser.dll", "bin/libLLVMAsmPrinter.dll",
        "bin/libLLVMBinaryFormat.dll", "bin/libLLVMBitReader.dll", "bin/libLLVMBitWriter.dll",
        "bin/libLLVMBitstreamReader.dll", "bin/libLLVMCFGuard.dll", "bin/libLLVMCGData.dll",
        "bin/libLLVMCodeGen.dll", "bin/libLLVMCodeGenTypes.dll", "bin/libLLVMCore.dll", "bin/libLLVMCoroutines.dll",
        "bin/libLLVMCoverage.dll", "bin/libLLVMDebugInfoBTF.dll", "bin/libLLVMDebugInfoCodeView.dll",
        "bin/libLLVMDebugInfoDWARF.dll", "bin/libLLVMDebugInfoDWARFLowLevel.dll", "bin/libLLVMDebugInfoGSYM.dll",
        "bin/libLLVMDebugInfoMSF.dll", "bin/libLLVMDebugInfoPDB.dll", "bin/libLLVMDemangle.dll",
        "bin/libLLVMFrontendAtomic.dll", "bin/libLLVMFrontendDirective.dll", "bin/libLLVMFrontendDriver.dll",
        "bin/libLLVMFrontendHLSL.dll", "bin/libLLVMFrontendOffloading.dll", "bin/libLLVMFrontendOpenMP.dll",
        "bin/libLLVMGlobalISel.dll", "bin/libLLVMHipStdPar.dll", "bin/libLLVMIRPrinter.dll",
        "bin/libLLVMIRReader.dll", "bin/libLLVMInstCombine.dll", "bin/libLLVMInstrumentation.dll",
        "bin/libLLVMLTO.dll", "bin/libLLVMLinker.dll", "bin/libLLVMMC.dll", "bin/libLLVMMCDisassembler.dll",
        "bin/libLLVMMCParser.dll", "bin/libLLVMMIRParser.dll", "bin/libLLVMNVPTXCodeGen.dll",
        "bin/libLLVMNVPTXDesc.dll", "bin/libLLVMNVPTXInfo.dll", "bin/libLLVMObjCARCOpts.dll",
        "bin/libLLVMObject.dll", "bin/libLLVMOption.dll", "bin/libLLVMPasses.dll", "bin/libLLVMPlugins.dll",
        "bin/libLLVMProfileData.dll", "bin/libLLVMRemarks.dll", "bin/libLLVMSandboxIR.dll",
        "bin/libLLVMScalarOpts.dll", "bin/libLLVMSelectionDAG.dll", "bin/libLLVMSupport.dll",
        "bin/libLLVMSymbolize.dll", "bin/libLLVMTarget.dll", "bin/libLLVMTargetParser.dll", "bin/libLLVMTextAPI.dll",
        "bin/libLLVMTextAPIBinaryReader.dll", "bin/libLLVMTransformUtils.dll", "bin/libLLVMVectorize.dll",
        "bin/libLLVMWebAssemblyAsmParser.dll", "bin/libLLVMWebAssemblyCodeGen.dll", "bin/libLLVMWebAssemblyDesc.dll",
        "bin/libLLVMWebAssemblyInfo.dll", "bin/libLLVMWebAssemblyUtils.dll", "bin/libLLVMWindowsDriver.dll",
        "bin/libLLVMX86AsmParser.dll", "bin/libLLVMX86CodeGen.dll", "bin/libLLVMX86Desc.dll",
        "bin/libLLVMX86Info.dll", "bin/libLLVMipo.dll", "bin/libclangAPINotes.dll", "bin/libclangAST.dll",
        "bin/libclangASTMatchers.dll", "bin/libclangAnalysis.dll", "bin/libclangAnalysisLifetimeSafety.dll",
        "bin/libclangBasic.dll", "bin/libclangCodeGen.dll", "bin/libclangCrossTU.dll",
        "bin/libclangDependencyScanning.dll", "bin/libclangDriver.dll", "bin/libclangEdit.dll",
        "bin/libclangExtractAPI.dll", "bin/libclangFrontend.dll", "bin/libclangFrontendTool.dll",
        "bin/libclangInstallAPI.dll", "bin/libclangLex.dll", "bin/libclangOptions.dll", "bin/libclangParse.dll",
        "bin/libclangRewrite.dll", "bin/libclangRewriteFrontend.dll",
        "bin/libclangScalableStaticAnalysisAnalyses.dll", "bin/libclangScalableStaticAnalysisCore.dll",
        "bin/libclangScalableStaticAnalysisFrontend.dll",
        "bin/libclangScalableStaticAnalysisSourceTransformation.dll", "bin/libclangSema.dll",
        "bin/libclangSerialization.dll", "bin/libclangStaticAnalyzerCheckers.dll",
        "bin/libclangStaticAnalyzerCore.dll", "bin/libclangStaticAnalyzerFrontend.dll", "bin/libclangSupport.dll",
        "bin/libclangToolingCore.dll", "bin/libclangUnifiedSymbolResolution.dll", "bin/libgcc_s_seh-1.dll",
        "bin/libgmp-10.dll", "bin/libstdc++-6.dll", "bin/libwinpthread-1.dll", "bin/libz3.dll", "bin/libzstd.dll",
        "bin/zlib1.dll",
    },
    # dossiers gardés en entier : en-têtes C/C++, CRT et bibliothèques d'import de MinGW-w64
    "dossiers": ("include/c++/", "x86_64-w64-mingw32/include/", "x86_64-w64-mingw32/lib/", _LIBGCC + "include/",
                 _LIBGCC + "include-fixed/", "lib/clang/23/include/"),   # en-têtes propres à Clang
}
GARDER_GLSLANG = {"fichiers": {"bin/glslang.exe", "bin/glslang", "bin/glslangValidator"}, "dossiers": ()}


def garder(outil, rel):
    """Le fichier `rel` (relatif au dossier de l'outil, séparateurs « / ») sert-il à la construction ?"""
    regles = {"gcc": GARDER_GCC, "glslang": GARDER_GLSLANG}.get(outil)
    if regles is None:   # python et ses modules : tout est utile
        return True
    rel = rel.replace("\\", "/")
    return rel in regles["fichiers"] or rel.startswith(regles["dossiers"])


def alleger(dossier, outil):
    """Supprime de l'outil installé dans `dossier` ce que la construction n'utilise pas (voir GARDER_GCC)."""
    n = taille = 0
    for racine, _, fichiers in os.walk(dossier, topdown=False):
        for f in fichiers:
            p = os.path.join(racine, f)
            if not garder(outil, os.path.relpath(p, dossier)):
                taille += os.path.getsize(p)
                os.remove(p)
                n += 1
        if racine != dossier and not os.listdir(racine):
            os.rmdir(racine)
    return n, taille


def telecharger(url, chemin):
    if os.environ.get("RECOMP_OUTILS_SANS_RESEAU"):   # vérifications : une mise à jour ne doit rien télécharger
        sys.exit(f"  download refused (RECOMP_OUTILS_SANS_RESEAU): {url}")
    import ssl
    import urllib.error
    req = urllib.request.Request(url, headers={"User-Agent": "starfox-recomp-outils/1.0"})
    try:
        resp = urllib.request.urlopen(req, timeout=120)
    except urllib.error.URLError as e:
        if isinstance(getattr(e, "reason", None), ssl.SSLError):
            resp = urllib.request.urlopen(req, timeout=120, context=ssl._create_unverified_context())
        else:
            raise
    with resp as r, open(chemin + ".part", "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        lu, dernier = 0, -1
        while True:
            b = r.read(1 << 20)
            if not b:
                break
            f.write(b)
            lu += len(b)
            pct = lu * 100 // total if total else 0
            if pct // 10 != dernier:
                dernier = pct // 10
                print(f"    {lu / 1e6:6.1f} MB" + (f" / {total / 1e6:.1f} MB" if total else ""), flush=True)
    os.replace(chemin + ".part", chemin)


def empreinte(chemin):
    h = hashlib.sha256()
    with open(chemin, "rb") as f:
        for b in iter(lambda: f.read(1 << 22), b""):
            h.update(b)
    return h.hexdigest()


def extraire(archive, dest, sans_racine):
    """Extraction protégée (aucun chemin absolu ni « .. ») ; `sans_racine` retire le dossier de tête de l'archive."""
    dest = os.path.abspath(dest)
    if archive.endswith((".tar.gz", ".tar.xz", ".tgz")):   # Linux : droits (exécutables) et liens gardés
        with tarfile.open(archive) as t:
            for m in t.getmembers():
                nom = m.name.replace("\\", "/")
                if sans_racine:
                    nom = nom.split("/", 1)[1] if "/" in nom else ""
                if not nom:
                    continue
                cible = os.path.abspath(os.path.join(dest, nom))
                if not cible.startswith(dest + os.sep) or os.path.isabs(nom) or ".." in nom.split("/"):
                    raise RuntimeError(f"path refused in {os.path.basename(archive)}: {m.name}")
                m.name = nom
                t.extract(m, dest, filter="tar")
        return
    with zipfile.ZipFile(archive) as z:
        for m in z.infolist():
            nom = m.filename.replace("\\", "/")
            if sans_racine:
                nom = nom.split("/", 1)[1] if "/" in nom else ""
            if not nom:
                continue
            cible = os.path.abspath(os.path.join(dest, nom))
            if not cible.startswith(dest + os.sep) or os.path.isabs(nom) or ".." in nom.split("/"):
                raise RuntimeError(f"path refused in {os.path.basename(archive)}: {m.filename}")
            if nom.endswith("/"):
                os.makedirs(cible, exist_ok=True)
                continue
            os.makedirs(os.path.dirname(cible), exist_ok=True)
            if os.name != "nt" and ((m.external_attr >> 16) & 0o170000) == 0o120000:   # lien symbolique (Linux)
                if os.path.lexists(cible):
                    os.remove(cible)
                os.symlink(z.read(m).decode(), cible)
                continue
            with z.open(m) as s, open(cible, "wb") as d:
                shutil.copyfileobj(s, d, 1 << 20)
            droits = (m.external_attr >> 16) & 0o777
            if droits and os.name != "nt":   # Linux : bit d'exécution (glslang)
                os.chmod(cible, droits)


def regler_python(dossier):
    """Python embarquable : active site-packages (fichier ._pth)."""
    for f in os.listdir(dossier):
        if f.endswith("._pth"):
            p = os.path.join(dossier, f)
            lignes = [l.rstrip("\r\n") for l in open(p, encoding="utf-8")]
            lignes = [("import site" if l.strip() == "#import site" else l) for l in lignes]
            if "Lib\\site-packages" not in lignes:
                lignes.insert(len(lignes) - 1 if lignes and lignes[-1].startswith("import site") else len(lignes),
                              "Lib\\site-packages")
            if "import site" not in lignes:
                lignes.append("import site")
            open(p, "w", encoding="utf-8", newline="\r\n").write("\n".join(lignes) + "\n")
    os.makedirs(os.path.join(dossier, "Lib", "site-packages"), exist_ok=True)


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    ap = argparse.ArgumentParser()
    ap.add_argument("--dest", default=os.path.join(RECOMP, "outils"))
    ap.add_argument("--garder-archives", action="store_true")
    ap.add_argument("--complet", action="store_true", help="garder tout GCC et glslang (gdb… : développement)")
    ap.add_argument("--niveau", action="store_true",
                    help="remplacer aussi une archive précédente encore acceptée (compilateur sans Clang de la 1.0.2)")
    a = ap.parse_args()
    dest = os.path.abspath(a.dest)
    archives = os.path.join(dest, "_archives")
    os.makedirs(archives, exist_ok=True)
    marques = os.path.join(dest, ".installe")
    os.makedirs(marques, exist_ok=True)
    gardes = {}   # outil → empreinte de l'archive précédente laissée en place
    for i, o in enumerate(OUTILS):
        fichier = os.path.join(archives, o["url"].rsplit("/", 1)[1])
        print(f"{o['nom']} {o['version']}", flush=True)
        marque = os.path.join(marques, o["nom"])
        vue = open(marque, encoding="utf-8").read().strip() if os.path.exists(marque) else ""
        deja = vue == o["sha256"]
        if vue in o.get("acceptes", ()) and not a.niveau and os.path.isdir(os.path.join(dest, o["dest"])):
            gardes[o["nom"]] = vue
            print(f"  previous version kept (archive {vue[:12]}…); --niveau installs this one", flush=True)
            continue
        # Python réinstallé : ses modules aussi (ils sont dans son dossier)
        if deja and not any(p["dest"] == "python" and not os.path.exists(os.path.join(marques, p["nom"])) for p in OUTILS):
            print("  already installed", flush=True)
            continue
        # fichier seul (DLL du FSR, du DLSS) déjà à sa place avec la bonne empreinte : rien à télécharger
        place = os.path.join(dest, o["dest"], os.path.basename(fichier))
        if o.get("fichier") and os.path.exists(place) and empreinte(place) == o["sha256"]:
            with open(marque, "w", encoding="utf-8") as f:
                f.write(o["sha256"] + "\n")
            print("  already there, SHA-256 hash verified", flush=True)
            continue
        if not (os.path.exists(fichier) and empreinte(fichier) == o["sha256"]):
            print(f"  download: {o['url']}", flush=True)
            telecharger(o["url"], fichier)
        h = empreinte(fichier)
        if h != o["sha256"]:
            os.remove(fichier)
            sys.exit(f"  HASH DIFFERS for {o['nom']}: {h} (expected {o['sha256']}): archive deleted")
        print(f"  SHA-256 hash verified: {h}", flush=True)
        cible = os.path.join(dest, o["dest"])
        if o["nom"] in ("python", "gcc", "glslang", "zig") and os.path.isdir(cible):
            shutil.rmtree(cible)
        os.makedirs(cible, exist_ok=True)
        if o.get("fichier"):
            shutil.copyfile(fichier, place)
        else:
            extraire(fichier, cible, o["racine"])
        if o["nom"] in ("gcc", "glslang") and not a.complet:
            n, taille = alleger(cible, o["nom"])
            print(f"  slimmed down: {n} files not needed for the build removed ({taille / 1e6:.0f} MB)", flush=True)
        if o["nom"] == "python" and os.name == "nt":
            regler_python(cible)
        if o["nom"] == "python":
            for p in OUTILS:   # les modules seront réinstallés dans ce nouveau Python
                if p["dest"].startswith("python/") and os.path.exists(os.path.join(marques, p["nom"])):
                    os.remove(os.path.join(marques, p["nom"]))
        with open(marque, "w", encoding="utf-8") as f:
            f.write(o["sha256"] + "\n")
        print(f"  installed in {cible}", flush=True)
    with open(os.path.join(dest, "LISEZMOI.txt"), "w", encoding="utf-8-sig", newline="\r\n") as f:
        f.write("Outils de construction fournis avec le launcher (téléchargés depuis leurs sources officielles,\n"
                "empreintes SHA-256 vérifiées par recomp/launcher/outils.py). GCC et glslang sont réduits aux fichiers\n"
                "que la construction utilise ; les fichiers gardés sont inchangés.\n"
                "Licences et liens vers le code source de chaque outil : THIRD_PARTY_NOTICES.txt et le dossier\n"
                "LICENCES, à la racine du paquet.\n\n")
        for o in OUTILS:
            if o["nom"] in gardes:
                f.write(f"{o['nom']} : archive précédente gardée (SHA-256 {gardes[o['nom']]}), même source, sans Clang ;\n"
                        f"  licence : {o['licence']}\n  version actuelle, installée par « outils.py --niveau » :\n")
            f.write(f"{o['nom']} {o['version']}\n  source : {o['url']}\n  SHA-256 : {o['sha256']}\n  licence : {o['licence']}\n\n")
    if not a.garder_archives:
        shutil.rmtree(archives, ignore_errors=True)
    print("tools ready", flush=True)


if __name__ == "__main__":
    main()

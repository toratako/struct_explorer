"""Supply VirtualBox's legacy compiler and SDK parsing contexts."""

import argparse
import json
import re
import shlex
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    source = args.source.resolve()
    directory = source / ".struct-explorer"
    directory.mkdir(exist_ok=True)
    original = source / "src/VBox/Devices/Graphics/DevVGA-SVGA3d-glLdr.cpp"
    contents, count = re.subn(
        r"\*\(PFNRT \*\)&pfn_##ProcName = pfnRet = ([^;\n]+);",
        r"pfnRet = \1; __builtin_memcpy(&pfn_##ProcName, &pfnRet, sizeof(pfnRet));",
        original.read_text(),
    )
    if count != 2:
        raise ValueError("Unexpected GL symbol-loader pointer assignments")
    # Clang rejects the GNU nothrow typedef through this double-pointer cast.
    # Copy the same function-pointer bytes; retain every declaration and line.
    overlay = directory / "gl-loader.cpp"
    overlay.write_text(contents)
    limits = source / "src/VBox/ExtPacks/VBoxDTrace/include/VBoxDTraceLibCWrappers.h"
    limits_text = limits.read_text()
    if limits_text.count("#  include <syslimits.h>") != 1:
        raise ValueError("Unexpected DTrace system-limits include")
    limits_overlay = directory / "dtrace-libc.h"
    # GCC's retired syslimits.h only forwards to the system limits.h.
    # Use that real header, retaining all declarations and source line numbers.
    limits_overlay.write_text(
        limits_text.replace("#  include <syslimits.h>", "#  include <limits.h>")
    )
    vfs = directory / "gl-loader-vfs.json"
    vfs.write_text(
        json.dumps(
            {
                "version": 0,
                "use-external-names": False,
                "roots": [
                    {
                        "type": "file",
                        "name": str(original),
                        "external-contents": str(overlay),
                    },
                    {
                        "type": "file",
                        "name": str(limits),
                        "external-contents": str(limits_overlay),
                    },
                ],
            },
            indent=2,
        )
        + "\n"
    )
    commands = json.loads((source / "compile_commands.json").read_text())
    commands.extend(json.loads((source / "compile_commands.kernel.json").read_text()))
    # Qt 6.12 no longer supplies these classes through earlier transitive
    # includes. Import their real SDK declarations where the source uses them.
    qt_includes = {
        "VBoxAboutDlg.cpp": "QFile",
        "UIWizardExportAppPageExpert.cpp": "QFileInfo",
        "UIWizardExportAppPageVMs.cpp": "QFileInfo",
        "UIWizardImportAppPageSource.cpp": "QFile",
        "UIBootFailureDialog.cpp": "QFileInfo",
        "UIHelpBrowserWidget.cpp": "QFile",
        "UIHelpViewer.cpp": "QFileInfo",
        "UIStorageSettingsEditor.cpp": "QFileInfo",
        "UIDetailsElement.cpp": "QFileInfo",
    }
    for command in commands:
        file = (Path(command["directory"]) / command["file"]).resolve()
        extra = []
        if file == original:
            extra += ["-ivfsoverlay", str(vfs)]
        if file.name in {"dt_grammar.c", "dt_lex.c"} and "VBoxDTrace" in file.parts:
            extra += ["-ivfsoverlay", str(vfs)]
        if file.name == "dt_grammar.c" and "VBoxDTrace" in file.parts:
            extra += ["-include", "dt_impl.h"]
        if file.name == "VBoxGuestR3LibRuntimeXF86.cpp":
            # This freestanding compatibility unit uses XFree86's C runtime,
            # not the hosted C++ math/stdlib wrappers pulled in by newer GCC.
            extra += ["-nostdinc++"]
        if file.name in qt_includes:
            extra += ["-include", qt_includes[file.name]]
        if extra:
            argv = command.get("arguments") or shlex.split(command["command"])
            command["arguments"] = [*argv, *extra]
            command.pop("command", None)

    def wrapper(name, file, text, *, kernel=False):
        context = next(
            c
            for c in commands
            if Path(c["file"]).name == file
            and (kernel or "-DIN_RING0" not in c.get("arguments", []))
        )
        path = directory / (name + "-headers." + ("c" if kernel else "cpp"))
        path.write_text(text)
        original = (Path(context["directory"]) / context["file"]).resolve()
        argv = context.get("arguments") or shlex.split(context["command"])
        argv = [
            str(path)
            if not a.startswith("-")
            and (Path(context["directory"]) / a).resolve() == original
            else a
            for a in argv
        ]
        commands.append(
            {
                "directory": context["directory"],
                "file": str(path),
                "arguments": [*argv, "-I" + str(source)],
            }
        )

    wrapper(
        "com",
        "ConsoleImpl.cpp",
        "#include <VBox/com/com.h>\n#include <VBox/com/VirtualBox.h>\n"
        "#include <VBox/com/ptr.h>\nusing namespace com;\n#include <VBox/com/mtlist.h>\n",
    )
    wrapper("rest", "ministring.cpp", "#include <iprt/cpp/restanyobject.h>\n")
    wrapper(
        "netlib",
        "ConsoleImpl.cpp",
        "#include <string>\n#include <VBox/com/com.h>\n#include <VBox/com/VirtualBox.h>\n"
        "#include <VBox/com/ptr.h>\n#include <iprt/net.h>\n#include <iprt/getopt.h>\n"
        "#include <VBox/intnet.h>\nusing namespace com;\n"
        '#include "src/VBox/NetworkServices/NetLib/VBoxNetBaseService.h"\n',
    )
    wrapper(
        "wayland",
        "clipboard-wayland.cpp",
        '#include "src/VBox/Additions/x11/VBoxClient/VBoxClient.h"\n'
        '#include "src/VBox/Additions/x11/VBoxClient/wayland-helper.h"\n'
        '#include "src/VBox/Additions/x11/VBoxClient/wayland-helper-ipc.h"\n'
        '#include "src/VBox/Additions/x11/VBoxClient/wayland-helper-xdcp-common.h"\n',
    )
    wrapper(
        "driver",
        "SUPDrv.c",
        f'#include "{source}/include/iprt/linux/version.h"\n'
        f'#include "{source}/include/VBox/VBoxLnxModInline.h"\n'
        '#include "src/VBox/HostDrivers/Support/SUPDrvInternal.h"\n'
        '#include "src/VBox/HostDrivers/Support/SUPDrvIDC.h"\n'
        '#include "src/VBox/HostDrivers/Support/SUPR0IdcClientInternal.h"\n',
        kernel=True,
    )
    wrapper(
        "sharedfolders",
        "vfsmod.c",
        f'#include "{source}/src/VBox/Additions/common/VBoxGuest/lib/VBoxGuestR0LibInternal.h"\n'
        f'#include "{source}/include/VBox/VBoxGuestLibSharedFolders.h"\n'
        f'#include "{source}/include/VBox/VBoxGuestLibSharedFoldersInline.h"\n'
        '#include "src/VBox/Additions/linux/sharedfolders/vfsmod.h"\n',
        kernel=True,
    )
    (source / "compile_commands.indexer.json").write_text(
        json.dumps(commands, indent=2) + "\n"
    )


if __name__ == "__main__":
    main()

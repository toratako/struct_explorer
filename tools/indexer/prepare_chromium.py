"""Prepare Chromium SDK paths and native contexts for unused project headers."""

import argparse
import hashlib
import json
import os
import shlex
import shutil
import tempfile
from pathlib import Path

HEADER_CONTEXTS = {
    "chrome/enterprise_companion/dm_client.h": (
        "chrome/enterprise_companion/dm_client.cc",
        (),
    ),
    "chrome/enterprise_companion/enterprise_companion_service.h": (
        "chrome/enterprise_companion/enterprise_companion_service.cc",
        (),
    ),
    "chrome/enterprise_companion/enterprise_companion_status.h": (
        "chrome/enterprise_companion/enterprise_companion_status.cc",
        (),
    ),
    "chrome/enterprise_companion/event_logger.h": (
        "chrome/enterprise_companion/event_logger.cc",
        (),
    ),
    # prefs.cc includes the complete FilePath before this private header.
    "chrome/updater/prefs_impl.h": (
        "chrome/updater/prefs.cc",
        ("base/files/file_path.h",),
    ),
    "components/segmentation_platform/embedder/home_modules/tips_manager/signal_constants.h": (
        "components/segmentation_platform/embedder/home_modules/tips_manager/tips_manager.cc",
        (),
    ),
    "components/segmentation_platform/embedder/home_modules/tips_manager/tips_manager.h": (
        "components/segmentation_platform/embedder/home_modules/tips_manager/tips_manager.cc",
        (),
    ),
    "components/tabs/public/direct_child_walker.h": (
        "components/tabs/impl/tab_collection.cc",
        (),
    ),
    "ui/accessibility/ax_tree_source_annotator.h": (
        "ui/accessibility/ax_node_data.cc",
        ("ui/accessibility/ax_node_data.h",),
    ),
}

MOJOM_CONTEXTS = {
    "chrome/browser/media/media_engagement_score_details": "send-validation",
    "chrome/enterprise_companion/mojom/enterprise_companion": "params-data",
    "chrome/services/file_util/public/mojom/safe_archive_analyzer": "send-validation",
    "components/data_sharing/public/protocol/group_data": "send-validation",
    "components/os_crypt/async/common/algorithm": "send-validation",
    "components/safe_browsing/content/common/safe_browsing": "send-validation",
    "components/safe_browsing/core/common/safe_browsing_url_checker": "send-validation",
    "content/public/common/webplugininfo": "send-validation",
    "mojo/public/mojom/base/absl_status": "send-validation",
    "mojo/public/mojom/base/application_state": "send-validation",
    "mojo/public/mojom/base/battery_power_status": "send-validation",
    "mojo/public/mojom/base/file_error": "send-validation",
    "mojo/public/mojom/base/memory_pressure_level": "send-validation",
    "mojo/public/mojom/base/message_pump_type": "send-validation",
    "mojo/public/mojom/base/process_priority": "send-validation",
    "mojo/public/mojom/base/text_direction": "send-validation",
    "mojo/public/mojom/base/thread_type": "send-validation",
    "sandbox/policy/mojom/context": "send-validation",
    "sandbox/policy/mojom/sandbox": "send-validation",
    "services/network/public/mojom/network_types": "send-validation",
    "components/services/font_data/public/mojom/font_data_service": "blink",
    "services/viz/public/mojom/compositing/internal/singleplanar_format": "send-validation",
    "third_party/blink/public/mojom/commit_result/commit_result": "send-validation",
    "third_party/blink/public/mojom/css/preferred_color_scheme": "send-validation",
    "third_party/blink/public/mojom/css/preferred_contrast": "send-validation",
    "third_party/blink/public/mojom/devtools/console_message": "send-validation",
    "third_party/blink/public/mojom/forms/form_control_type": "send-validation",
    "third_party/blink/public/mojom/input/focus_type": "send-validation",
    "third_party/blink/public/mojom/input/gesture_event": "send-validation",
    "third_party/blink/public/mojom/input/handwriting_gesture_result": "send-validation",
    "third_party/blink/public/mojom/input/input_event": "send-validation",
    "third_party/blink/public/mojom/input/input_event_result": "send-validation",
    "third_party/blink/public/mojom/input/pointer_lock_result": "send-validation",
    "third_party/blink/public/mojom/input/scroll_direction": "send-validation",
    "third_party/blink/public/mojom/manifest/application_context": "send-validation",
    "third_party/blink/public/mojom/manifest/display_mode": "send-validation",
    "third_party/blink/public/mojom/manifest/manifest_migration_behavior": "send-validation",
    "third_party/blink/public/mojom/origin_trials/origin_trial_feature": "send-validation",
    "third_party/blink/public/mojom/permissions_policy/document_policy_feature": "send-validation",
    "third_party/blink/public/mojom/permissions_policy/policy_disposition": "send-validation",
    "third_party/blink/public/mojom/runtime_feature_state/runtime_feature": "send-validation",
    "third_party/blink/public/mojom/scheduler/web_scheduler_tracked_feature": "send-validation",
    "third_party/blink/public/mojom/script/script_evaluation_params": "send-validation",
    "third_party/blink/public/mojom/script/script_type": "send-validation",
    "third_party/blink/public/mojom/scroll/scroll_enums": "send-validation",
    "third_party/blink/public/mojom/scroll/scrollbar_mode": "send-validation",
    "third_party/blink/public/mojom/security_context/insecure_request_policy": "send-validation",
    "third_party/blink/public/mojom/selection_menu/selection_menu_behavior": "send-validation",
    "third_party/blink/public/mojom/site_engagement/site_engagement": "send-validation",
    "third_party/blink/public/mojom/storage_key/ancestor_chain_bit": "send-validation",
    "third_party/blink/public/mojom/use_counter/metrics/css_property_id": "send-validation",
    "third_party/blink/public/mojom/use_counter/metrics/web_feature": "send-validation",
    "third_party/blink/public/mojom/use_counter/metrics/webdx_feature": "send-validation",
    "third_party/blink/public/mojom/webshare/share_error": "send-validation",
    "ui/base/dragdrop/mojom/drag_drop_types": "send-validation",
    "ui/base/mojom/dialog_button": "send-validation",
    "ui/base/mojom/menu_source_type": "send-validation",
    "ui/base/mojom/themes": "send-validation",
    "ui/base/mojom/ui_base_types": "send-validation",
    "ui/base/mojom/window_show_state": "send-validation",
    "ui/color/color_id": "send-validation",
    "ui/color/scheme_variant": "send-validation",
}


def default_header_contexts(build):
    contexts = dict(HEADER_CONTEXTS)
    # Generated fragments expect the interface declarations before their own
    # serializer/parameter definitions. Keep the full binding's native flags.
    for module, suffix in MOJOM_CONTEXTS.items():
        stem = build / "gen" / (module + ".mojom")
        contexts[str(stem) + f"-{suffix}.h"] = (
            str(stem) + ("-blink.cc" if suffix == "blink" else ".cc"),
            () if suffix == "blink" else (module + ".mojom.h",),
        )
    return contexts


def header_commands(source, build, contexts):
    requested = {
        name: value for name, value in contexts.items() if (source / name).is_file()
    }
    if not requested:
        return []
    backend = json.loads((build / "compile_commands.json").read_text())
    by_file = {}
    for row in backend:
        file = (Path(row["directory"]) / row["file"]).resolve()
        by_file.setdefault(file, []).append(row)
    result = []
    for header, (original, includes) in requested.items():
        rows = by_file.get(source / original, [])
        if len(rows) != 1:
            raise ValueError(f"Expected one native context for {header}: {original}")
        row = dict(rows[0])
        arguments = row.get("arguments") or shlex.split(row["command"])
        if arguments.count(row["file"]) != 1:
            raise ValueError(f"Ambiguous native input: {original}")
        position = arguments.index(row["file"])
        file = source / header
        row["arguments"] = [
            *arguments[:position],
            "-x",
            "c++",
            str(file),
            *arguments[position + 1 :],
            *(value for name in includes for value in ("-include", name)),
        ]
        row.pop("command", None)
        row["file"] = str(file)
        result.append(row)
    return result


def sdk_fingerprint(root):
    entries = []
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            value = ["link", os.readlink(path)]
        elif path.is_file():
            value = ["file", hashlib.sha256(path.read_bytes()).hexdigest()]
        else:
            continue
        entries.append([path.relative_to(root).as_posix(), value])
    return hashlib.sha256(json.dumps(entries).encode()).hexdigest()


def external_sdk(source, sdk, cache):
    fingerprint = sdk_fingerprint(sdk)
    destination = (cache / fingerprint / sdk.name).resolve()
    if destination.is_relative_to(source):
        raise ValueError("The SDK cache must be outside the Chromium source tree")
    if destination.exists():
        if sdk_fingerprint(destination) != fingerprint:
            raise ValueError(f"Changed cached SDK: {destination}")
        return destination
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temporary:
        copied = Path(temporary) / sdk.name
        shutil.copytree(sdk, copied, symlinks=True)
        if sdk_fingerprint(copied) != fingerprint:
            raise ValueError(f"SDK changed while copying: {sdk}")
        copied.rename(destination)
    return destination


def prepare(source, build, cache, contexts=None):
    commands = json.loads((build / "compile_commands.chrome.json").read_text())
    copies = {}
    changed = []
    for row in commands:
        directory = Path(row["directory"])
        file = (directory / row["file"]).resolve()
        if not file.is_relative_to(source / "ui/qt"):
            continue
        arguments = row.get("arguments") or shlex.split(row["command"])
        sysroots = [
            a.removeprefix("--sysroot=")
            for a in arguments
            if a.startswith("--sysroot=")
        ]
        if len(sysroots) != 1:
            raise ValueError(f"Expected one Qt system SDK: {file}")
        spelling = sysroots[0]
        sdk = (directory / spelling).resolve()
        if not sdk.is_relative_to(source):
            continue
        if sdk not in copies:
            copies[sdk] = external_sdk(source, sdk, cache)
        destination = copies[sdk]
        rewritten = []
        for argument in arguments:
            if argument == "--sysroot=" + spelling:
                argument = "--sysroot=" + str(destination)
            elif argument.startswith("-isystem" + spelling + "/"):
                argument = (
                    "-isystem"
                    + str(destination)
                    + argument[len("-isystem" + spelling) :]
                )
            elif spelling in argument:
                raise ValueError(f"Unrecognized SDK argument: {argument}")
            rewritten.append(argument)
        # The compiler still reads exactly the same SDK and computes its ABI.
        # Only the SDK's storage location changes; it is not Chromium-owned code.
        row.pop("command", None)
        row["arguments"] = rewritten
        changed.append(file.relative_to(source).as_posix())
    headers = header_commands(
        source,
        build,
        default_header_contexts(build) if contexts is None else contexts,
    )
    commands.extend(headers)
    output = build / "compile_commands.indexer.json"
    output.write_text(json.dumps(commands, indent=2) + "\n")
    (build / "struct-explorer-qt-sdks.json").write_text(
        json.dumps(
            {"commands": changed, "sdks": {str(k): str(v) for k, v in copies.items()}},
            indent=2,
        )
        + "\n"
    )
    print(
        f"{len(commands) - len(headers)} commands retained; "
        f"{len(changed)} Qt SDK contexts relocated; {len(headers)} header contexts added"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("build", type=Path)
    parser.add_argument("--sdk-cache", required=True, type=Path)
    args = parser.parse_args()
    prepare(args.source.resolve(), args.build.resolve(), args.sdk_cache.resolve())


if __name__ == "__main__":
    main()

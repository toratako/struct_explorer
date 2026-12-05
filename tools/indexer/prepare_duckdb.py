"""Supply DuckDB's isolated source and unused-header parsing prerequisites."""

import argparse
import json
import shlex
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("build", type=Path)
    args = parser.parse_args()
    source, build = args.source.resolve(), args.build.resolve()
    directory = build / "struct-explorer"
    directory.mkdir(exist_ok=True)
    original = source / "src/include/duckdb/parallel/task_counter.hpp"
    text = original.read_text()
    if text.count("task->Execute();") != 1:
        raise ValueError("Unexpected TaskCounter implementation")
    # Finish blocks until every task completes; the current Task API requires
    # PROCESS_ALL explicitly. Only this call changes, never the class layout.
    overlay = directory / "task_counter.hpp"
    overlay.write_text(
        text.replace(
            "task->Execute();", "task->Execute(TaskExecutionMode::PROCESS_ALL);"
        )
    )
    vfs = directory / "vfs.json"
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
                    }
                ],
            },
            indent=2,
        )
        + "\n"
    )
    wrapper = directory / "unused-headers.cpp"
    wrapper.write_text('#include "duckdb/parallel/task_counter.hpp"\n')
    commands = json.loads((build / "compile_commands.json").read_text())
    for command in commands:
        if Path(command["file"]) == source / "src/common/sort/sort_strategy.cpp":
            # The non-unity source returns unique_ptr<TupleDataCollection> but
            # only includes its forward declaration. Use the real definition
            # supplied by neighbouring sources in a unity build.
            command["arguments"] = (
                command.get("arguments") or shlex.split(command.pop("command"))
            ) + ["-include", "duckdb/common/types/row/tuple_data_collection.hpp"]
    context = next(
        c
        for c in commands
        if Path(c["file"]) == source / "src/parallel/task_scheduler.cpp"
    )
    arguments = context.get("arguments") or shlex.split(context["command"])
    commands.append(
        {
            "directory": context["directory"],
            "file": str(wrapper),
            "arguments": [
                str(wrapper)
                if not arg.startswith("-")
                and (Path(context["directory"]) / arg).resolve()
                == Path(context["file"])
                else arg
                for arg in arguments
            ]
            + ["-ivfsoverlay", str(vfs)],
        }
    )
    (build / "compile_commands.indexer.json").write_text(
        json.dumps(commands, indent=2) + "\n"
    )


if __name__ == "__main__":
    main()

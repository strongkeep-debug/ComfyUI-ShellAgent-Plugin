"""Static validation for ComfyUI API-format workflow prompts.

The validator is intentionally standalone: it does not import ComfyUI, does not
load custom nodes, and does not execute workflow code. That makes it safe to run
as a preflight check before the existing ShellAgent export path asks ComfyUI to
resolve nodes and dependencies.
"""

from __future__ import annotations

import keyword
import re
from collections import defaultdict
from typing import Any, Iterable


_VARIABLE_NAME_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")
_SHELLAGENT_INPUT_CLASSES = {
    "ShellAgentPluginInputText",
    "ShellAgentPluginInputInteger",
    "ShellAgentPluginInputFloat",
    "ShellAgentPluginInputImage",
    "ShellAgentPluginInputVideo",
    "ShellAgentPluginInputAudio",
    "ShellAgentPluginInputBoolean",
}
_SHELLAGENT_OUTPUT_CLASSES = {
    "ShellAgentPluginSaveImage",
    "ShellAgentPluginSaveImages",
    "ShellAgentPluginSaveVideoVHS",
    "ShellAgentPluginSaveAudio",
    "ShellAgentPluginSaveAudios",
    "ShellAgentPluginOutputText",
    "ShellAgentPluginOutputInteger",
    "ShellAgentPluginOutputFloat",
    "ShellAgentPluginOutputBoolean",
}


def _is_valid_variable_name(name: str) -> bool:
    return bool(_VARIABLE_NAME_RE.match(name)) and not keyword.iskeyword(name)


def _iter_links(value: Any) -> Iterable[tuple[str, int | None]]:
    """Yield ComfyUI-style node links from nested input values."""
    if (
        isinstance(value, list)
        and len(value) == 2
        and isinstance(value[0], (str, int))
        and isinstance(value[1], int)
    ):
        yield str(value[0]), value[1]
        return
    if isinstance(value, list):
        for item in value:
            yield from _iter_links(item)
    elif isinstance(value, dict):
        for item in value.values():
            yield from _iter_links(item)


def _add_error(errors: list[dict[str, Any]], code: str, message: str, node_id: str | None = None, **extra: Any) -> None:
    error: dict[str, Any] = {"code": code, "message": message}
    if node_id is not None:
        error["node_id"] = node_id
    error.update(extra)
    errors.append(error)


def validate_workflow_prompt(
    prompt: dict[str, Any],
    known_class_types: set[str] | None = None,
    blacklisted_class_types: set[str] | None = None,
) -> dict[str, Any]:
    """Validate a ComfyUI API prompt without executing or importing custom nodes.

    Args:
        prompt: API-format prompt mapping node IDs to node definitions.
        known_class_types: Optional allow-list of class_type values known to the
            caller. When provided, unknown class types are reported before the
            workflow reaches ComfyUI execution.
        blacklisted_class_types: Optional set of disallowed class_type values.

    Returns:
        A JSON-serializable validation report with `valid`, `errors`,
        `warnings`, and `node_count`.
    """
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    if not isinstance(prompt, dict):
        _add_error(errors, "invalid_prompt", "Workflow prompt must be a JSON object.")
        return {"valid": False, "errors": errors, "warnings": warnings, "node_count": 0}

    node_ids = {str(node_id) for node_id in prompt.keys()}
    input_names: dict[str, str] = {}
    output_names: dict[str, str] = {}
    graph: dict[str, set[str]] = defaultdict(set)

    for raw_node_id, node_info in prompt.items():
        node_id = str(raw_node_id)
        if not isinstance(node_info, dict):
            _add_error(errors, "invalid_node", "Node definition must be an object.", node_id)
            continue

        class_type = node_info.get("class_type")
        if not isinstance(class_type, str) or not class_type.strip():
            _add_error(errors, "missing_class_type", "Node is missing a non-empty class_type.", node_id)
            continue

        if known_class_types is not None and class_type not in known_class_types:
            _add_error(
                errors,
                "unknown_class_type",
                f"Node class_type {class_type!r} is not available in the provided node catalog.",
                node_id,
                class_type=class_type,
            )

        if blacklisted_class_types and class_type in blacklisted_class_types:
            _add_error(
                errors,
                "blacklisted_class_type",
                f"Node class_type {class_type!r} is blocked for ShellAgent deployment.",
                node_id,
                class_type=class_type,
            )

        inputs = node_info.get("inputs", {})
        if not isinstance(inputs, dict):
            _add_error(errors, "invalid_inputs", "Node inputs must be an object.", node_id)
            continue

        if class_type in _SHELLAGENT_INPUT_CLASSES and "input_name" in inputs:
            input_name = inputs.get("input_name")
            if not isinstance(input_name, str) or not _is_valid_variable_name(input_name):
                _add_error(errors, "invalid_input_name", "ShellAgent input_name must be a valid Python identifier.", node_id)
            elif input_name in input_names:
                _add_error(
                    errors,
                    "duplicate_input_name",
                    f"ShellAgent input_name {input_name!r} is already used by node {input_names[input_name]}.",
                    node_id,
                    first_node_id=input_names[input_name],
                    name=input_name,
                )
            else:
                input_names[input_name] = node_id

        if class_type in _SHELLAGENT_OUTPUT_CLASSES and "output_name" in inputs:
            output_name = inputs.get("output_name")
            if not isinstance(output_name, str) or not _is_valid_variable_name(output_name):
                _add_error(errors, "invalid_output_name", "ShellAgent output_name must be a valid Python identifier.", node_id)
            elif output_name in output_names:
                _add_error(
                    errors,
                    "duplicate_output_name",
                    f"ShellAgent output_name {output_name!r} is already used by node {output_names[output_name]}.",
                    node_id,
                    first_node_id=output_names[output_name],
                    name=output_name,
                )
            else:
                output_names[output_name] = node_id

        for source_node_id, output_index in _iter_links(inputs):
            if source_node_id not in node_ids:
                _add_error(
                    errors,
                    "dangling_link",
                    f"Input links to missing node {source_node_id!r}.",
                    node_id,
                    source_node_id=source_node_id,
                )
            elif source_node_id == node_id:
                _add_error(errors, "self_link", "Node cannot link to itself.", node_id)
            elif output_index is not None and output_index < 0:
                _add_error(errors, "invalid_output_index", "Linked output index must be non-negative.", node_id)
            else:
                graph[source_node_id].add(node_id)

    if not errors:
        cycle = _find_cycle(graph, node_ids)
        if cycle:
            _add_error(errors, "cycle_detected", "Workflow graph contains a cycle.", None, cycle=cycle)

    if not input_names and not output_names:
        warnings.append({"code": "no_shellagent_io", "message": "Workflow contains no ShellAgent input or output nodes."})

    return {
        "valid": not errors,
        "errors": errors,
        "warnings": warnings,
        "node_count": len(prompt),
    }


def _find_cycle(graph: dict[str, set[str]], node_ids: set[str]) -> list[str]:
    visiting: set[str] = set()
    visited: set[str] = set()
    stack: list[str] = []

    def visit(node_id: str) -> list[str]:
        if node_id in visiting:
            try:
                start = stack.index(node_id)
                return stack[start:] + [node_id]
            except ValueError:
                return [node_id, node_id]
        if node_id in visited:
            return []
        visiting.add(node_id)
        stack.append(node_id)
        for child in graph.get(node_id, set()):
            cycle = visit(child)
            if cycle:
                return cycle
        stack.pop()
        visiting.remove(node_id)
        visited.add(node_id)
        return []

    for node_id in node_ids:
        cycle = visit(node_id)
        if cycle:
            return cycle
    return []

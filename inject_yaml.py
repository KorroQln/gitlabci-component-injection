import sys
import re
from pathlib import Path

# Hardcoded component and stage
COMPONENT_STR = "- component: 'gitlab.com/your-group/your-project/components/secret-scanning@1.0.0'"
TEST_STAGE = "test"

def normalize_line(line: str) -> str:
    """Normalize line for duplicate detection: strip spaces, unify quotes, remove inline comments."""
    line = line.split("#", 1)[0].strip()  # remove inline comment
    return line.replace('"', "'")

def detect_indent(lines):
    """Detect indentation style (tabs or spaces) from first indented line."""
    for line in lines:
        m = re.match(r'^(\s+)\S', line)
        if m:
            return m.group(1)
    return "  "  # default to two spaces

def process_include_block(lines, start_index):
    """
    Convert scalar, single-line, or multi-line flow-style include to block list.
    Preserves inline comments.
    Returns last index of the include block and the indentation to use.
    """
    line = lines[start_index]
    m = re.match(r'^(\s*)include\s*:\s*(.*)$', line)
    indent = m.group(1)
    value = m.group(2).strip()
    last_index = start_index

    # Scalar include
    if value and not value.startswith("-") and not value.startswith(("{", "[")):
        lines[start_index] = f"{indent}include:"
        lines.insert(start_index + 1, f"{indent}  - {value}")
        last_index = start_index + 1

    # Single-line or multi-line flow-style include
    elif value.startswith("[") or value.endswith("]"):
        # Collect all lines part of the flow-style list
        flow_lines = [value]
        end_index = start_index
        while not flow_lines[-1].rstrip().endswith("]"):
            end_index += 1
            if end_index >= len(lines):
                break  # malformed YAML
            flow_lines.append(lines[end_index].strip())
        # Remove the original lines
        for _ in range(end_index - start_index + 1):
            lines.pop(start_index)
        # Flatten items while preserving comments
        items = []
        for l in flow_lines:
            l = l.strip().strip("[]")
            for part in l.split(","):
                part = part.strip()
                if not part:
                    continue
                content = part.split("#", 1)[0].strip().strip("'\"")
                comment = f" #{part.split('#',1)[1].strip()}" if "#" in part else ""
                items.append(f"{indent}  - {content}{comment}")
        # Insert back as block-style
        lines.insert(start_index, f"{indent}include:")
        for idx, item in enumerate(items):
            lines.insert(start_index + 1 + idx, item)
        last_index = start_index + len(items)

    # Detect existing '- item' lines under include
    i = last_index + 1
    while i < len(lines):
        if re.match(r'^\s*-\s+', lines[i]):
            last_index = i
            i += 1
        else:
            break

    return last_index, indent

def inject_component(lines):
    """Inject component into first top-level include or create one if missing."""
    injected = False
    file_indent = detect_indent(lines)
    for i, line in enumerate(lines):
        if re.match(r'^\s*include\s*:\s*.*', line) and line.lstrip() == line:
            last_index, indent = process_include_block(lines, i)
            last_indent = re.match(r'^(\s*)', lines[last_index]).group(1) if last_index > i else indent + file_indent

            # Avoid duplicates
            already_present = any(normalize_line(lines[j]) == normalize_line(COMPONENT_STR)
                                  for j in range(i+1, last_index+1))
            if not already_present:
                lines.insert(last_index + 1, f"{last_indent}{COMPONENT_STR}")

            injected = True
            break

    if not injected:
        # No top-level include → add at top after comments
        insert_pos = 0
        while insert_pos < len(lines) and lines[insert_pos].startswith("#"):
            insert_pos += 1
        lines = lines[:insert_pos] + ["include:", f"{file_indent}{COMPONENT_STR}"] + lines[insert_pos:]

    return lines

def ensure_test_stage(lines):
    """Ensure 'test' exists in the top-level stages block (block or flow-style)."""
    file_indent = detect_indent(lines)

    for i, line in enumerate(lines):
        m = re.match(r'^stages\s*:\s*(.*)$', line)
        if m:
            value = m.group(1).strip()
            # Flow-style stages
            if value.startswith("[") and value.endswith("]"):
                items = [s.split("#",1)[0].strip().strip("'\"") for s in value[1:-1].split(",")]
                if TEST_STAGE not in items:
                    items.append(TEST_STAGE)
                    lines[i] = f"stages: [{', '.join(items)}]"
                return lines
            # Block-style stages
            else:
                last_stage_index = None
                j = i + 1
                while j < len(lines):
                    if re.match(r'^\S', lines[j]) and not lines[j].startswith(" "):
                        break
                    stage_match = re.match(r'^\s*-\s*(\S+)', lines[j])
                    if stage_match:
                        stage_name = stage_match.group(1).split("#",1)[0].strip("'\"")
                        if stage_name == TEST_STAGE:
                            return lines
                        last_stage_index = j
                    j += 1
                indent = re.match(r'^(\s*)', lines[last_stage_index]).group(1) if last_stage_index else file_indent
                lines.insert(last_stage_index + 1 if last_stage_index else i + 1, f"{indent}- {TEST_STAGE}")
                return lines

    # No stages block → prepend at top after comments
    insert_pos = 0
    while insert_pos < len(lines) and lines[insert_pos].startswith("#"):
        insert_pos += 1
    lines = lines[:insert_pos] + ["stages:", f"{file_indent}- {TEST_STAGE}"] + lines[insert_pos:]
    return lines

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python script.py <yaml_file>")
        sys.exit(1)

    yaml_file_path = Path(sys.argv[1])

    try:
        with open(yaml_file_path, 'r', encoding='utf-8') as f:
            lines = f.read().splitlines()
    except Exception as e:
        print(f"[ERROR] Cannot read file: {e}")
        sys.exit(1)

    # Inject component and ensure test stage
    lines = inject_component(lines)
    lines = ensure_test_stage(lines)

    output_file = yaml_file_path.with_name(yaml_file_path.stem + "_modified.yml")
    try:
        with open(output_file, 'w', encoding='utf-8') as f:
            f.write("\n".join(lines) + "\n")
        print(f"Modified YAML saved as {output_file}")
    except Exception as e:
        print(f"[ERROR] Cannot write file: {e}")
        sys.exit(1)

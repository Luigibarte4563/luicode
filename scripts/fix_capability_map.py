with open(
    r"C:\Users\Administrator\Desktop\Project Agentic\luicode\tests\contracts\test_capability_map.py"
) as f:
    content = f.read()

# Fix the import - remove the misplaced import pytest
content = content.replace("import pytest\n", "")
content = content.replace("import pytest", "")

# Add import pytest after the docstring/imports
lines = content.split("\n")
insert_idx = 0
for i, line in enumerate(lines):
    if line.startswith("import ") or line.startswith("from "):
        insert_idx = i + 1
    elif (
        line.strip()
        and not line.startswith("#")
        and not line.startswith('"""')
        and insert_idx > 0
    ):
        break

lines.insert(insert_idx, "import pytest")
content = "\n".join(lines)

with open(
    r"C:\Users\Administrator\Desktop\Project Agentic\luicode\tests\contracts\test_capability_map.py",
    "w",
) as f:
    f.write(content)

print("Fixed")

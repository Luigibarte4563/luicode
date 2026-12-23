import re

with open(
    r"C:\Users\Administrator\Desktop\Project Agentic\luicode\tests\contracts\test_capability_map.py"
) as f:
    content = f.read()

# Add import pytest after the imports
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

# Add tier1 markers to test functions
test_funcs = re.findall(r"def (test_\w+)", content)
for func in test_funcs:
    content = content.replace(f"def {func}", f"@pytest.mark.tier1\ndef {func}")

with open(
    r"C:\Users\Administrator\Desktop\Project Agentic\luicode\tests\contracts\test_capability_map.py",
    "w",
) as f:
    f.write(content)

print(f"Added tier1 to {len(test_funcs)} tests")

import os

files_to_fix = [
    r"C:\Users\Administrator\Desktop\Project Agentic\luicode\tests\config\test_admin_credential_changes.py",
    r"C:\Users\Administrator\Desktop\Project Agentic\luicode\tests\config\test_admin_status.py",
    r"C:\Users\Administrator\Desktop\Project Agentic\luicode\tests\config\test_logging_config.py",
    r"C:\Users\Administrator\Desktop\Project Agentic\luicode\tests\contracts\test_admin_provider_manifest.py",
    r"C:\Users\Administrator\Desktop\Project Agentic\luicode\tests\contracts\test_capability_map.py",
    r"C:\Users\Administrator\Desktop\Project Agentic\luicode\tests\contracts\test_import_boundaries.py",
    r"C:\Users\Administrator\Desktop\Project Agentic\luicode\tests\contracts\test_nvidia_nim_cli_matrix.py",
    r"C:\Users\Administrator\Desktop\Project Agentic\luicode\tests\contracts\test_offline_startup.py",
    r"C:\Users\Administrator\Desktop\Project Agentic\luicode\tests\contracts\test_packaging_contracts.py",
    r"C:\Users\Administrator\Desktop\Project Agentic\luicode\tests\contracts\test_provider_catalog_order.py",
    r"C:\Users\Administrator\Desktop\Project Agentic\luicode\tests\contracts\test_smoke_config.py",
    r"C:\Users\Administrator\Desktop\Project Agentic\luicode\tests\contracts\test_stream_contracts.py",
]

for filepath in files_to_fix:
    with open(filepath) as f:
        content = f.read()

    # Check if pytest is already imported
    if "import pytest" not in content:
        # Add import pytest at the top after other imports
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

        with open(filepath, "w") as f:
            f.write(content)
        print(f"Added pytest import to {os.path.basename(filepath)}")

print("Done")

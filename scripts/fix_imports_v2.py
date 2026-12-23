import os

files_to_fix = [
    r'C:\Users\Administrator\Desktop\Project Agentic\luicode\tests\config\test_admin_credential_changes.py',
    r'C:\Users\Administrator\Desktop\Project Agentic\luicode\tests\config\test_admin_status.py',
    r'C:\Users\Administrator\Desktop\Project Agentic\luicode\tests\config\test_logging_config.py',
    r'C:\Users\Administrator\Desktop\Project Agentic\luicode\tests\contracts\test_admin_provider_manifest.py',
    r'C:\Users\Administrator\Desktop\Project Agentic\luicode\tests\contracts\test_capability_map.py',
    r'C:\Users\Administrator\Desktop\Project Agentic\luicode\tests\contracts\test_nvidia_nim_cli_matrix.py',
    r'C:\Users\Administrator\Desktop\Project Agentic\luicode\tests\contracts\test_provider_catalog_order.py',
    r'C:\Users\Administrator\Desktop\Project Agentic\luicode\tests\contracts\test_smoke_config.py',
    r'C:\Users\Administrator\Desktop\Project Agentic\luicode\tests\contracts\test_stream_contracts.py',
]

for filepath in files_to_fix:
    with open(filepath, 'r') as f:
        content = f.read()
    
    # Remove the misplaced import pytest
    content = content.replace('import pytest\n', '')
    content = content.replace('import pytest', '')
    
    # Find the right place to add import pytest (after docstring, before other imports)
    lines = content.split('\n')
    insert_idx = 0
    in_docstring = False
    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith('"""') or stripped.startswith("'''"):
            in_docstring = not in_docstring
        elif not in_docstring and (line.startswith('import ') or line.startswith('from ')):
            insert_idx = i
            break
    
    if insert_idx == 0:
        insert_idx = 1  # After docstring
    
    lines.insert(insert_idx, 'import pytest')
    content = '\n'.join(lines)
    
    with open(filepath, 'w') as f:
        f.write(content)
    print(f'Fixed {os.path.basename(filepath)}')

print('Done')
#!/usr/bin/env python3
import argparse
import re
import subprocess
import sys
import os
import json
from datetime import datetime
from typing import List, Dict, Optional, Tuple


def run_git_command(args: List[str], cwd: str = None) -> str:
    try:
        result = subprocess.run(
            ['git'] + args,
            capture_output=True,
            text=True,
            check=True,
            cwd=cwd or os.getcwd()
        )
        return result.stdout.strip()
    except subprocess.CalledProcessError as e:
        print(f"Git command failed: {e.stderr}", file=sys.stderr)
        sys.exit(1)


def get_git_log(since: Optional[str] = None) -> str:
    args = ['log', "--format=%H%n%s%n%b%n---END---"]
    if since:
        args.insert(1, f'{since}..HEAD')
    return run_git_command(args)


def parse_conventional_commit(subject: str, body: str) -> Optional[Dict]:
    header_pattern = r'^(\w+)(?:\(([^)]+)\))?(!)?:\s*(.+)$'
    match = re.match(header_pattern, subject)
    
    if not match:
        return None
    
    commit_type, scope, breaking, subject_text = match.groups()
    
    breaking_changes = []
    if breaking == '!':
        breaking_changes.append(subject_text)
    
    footer_pattern = r'^BREAKING CHANGE:\s*(.+)$'
    for line in body.split('\n'):
        footer_match = re.match(footer_pattern, line, re.IGNORECASE)
        if footer_match:
            breaking_changes.append(footer_match.group(1))
    
    return {
        'type': commit_type,
        'scope': scope,
        'subject': subject_text,
        'body': body,
        'breaking_changes': breaking_changes
    }


def parse_commits(git_log_output: str) -> List[Dict]:
    commits = []
    commit_blocks = git_log_output.split('---END---')
    
    for block in commit_blocks:
        block = block.strip()
        if not block:
            continue
        
        lines = block.split('\n')
        if len(lines) < 2:
            continue
        
        commit_hash = lines[0]
        subject = lines[1] if len(lines) > 1 else ''
        body = '\n'.join(lines[2:]) if len(lines) > 2 else ''
        
        parsed = parse_conventional_commit(subject, body)
        if parsed:
            parsed['hash'] = commit_hash
            commits.append(parsed)
    
    return commits


def parse_version(version: str) -> Tuple[int, int, int]:
    version = version.lstrip('v')
    match = re.match(r'(\d+)\.(\d+)\.(\d+)', version)
    if match:
        return int(match.group(1)), int(match.group(2)), int(match.group(3))
    return 0, 0, 0


def version_key(version: str) -> Tuple[int, int, int]:
    return parse_version(version)


def get_current_version() -> str:
    version_files = ['package.json', 'pyproject.toml']
    for vf in version_files:
        if os.path.exists(vf):
            if vf == 'package.json':
                with open(vf, 'r') as f:
                    data = json.load(f)
                    return data.get('version', '0.0.0')
            else:
                with open(vf, 'r') as f:
                    content = f.read()
                    match = re.search(r'version\s*=\s*["\']([^"\']+)["\']', content)
                    if match:
                        return match.group(1)
    
    try:
        tags = run_git_command(['tag', '-l', 'v*']).split('\n')
        version_tags = [t[1:] for t in tags if re.match(r'^v\d+\.\d+\.\d+$', t)]
        if version_tags:
            version_tags.sort(key=version_key, reverse=True)
            return version_tags[0]
    except:
        pass
    
    return '0.0.0'


def calculate_next_version(current_version: str, commits: List[Dict]) -> str:
    major, minor, patch = parse_version(current_version)
    
    has_breaking = any(len(c['breaking_changes']) > 0 for c in commits)
    has_feat = any(c['type'] == 'feat' for c in commits)
    has_fix = any(c['type'] == 'fix' for c in commits)
    
    if has_breaking:
        major += 1
        minor = 0
        patch = 0
    elif has_feat:
        minor += 1
        patch = 0
    elif has_fix:
        patch += 1
    else:
        return current_version
    
    return f'{major}.{minor}.{patch}'


def generate_changelog_content(version: str, commits: List[Dict], exclude_types: List[str] = None) -> str:
    exclude_types = exclude_types or []
    date = datetime.now().strftime('%Y-%m-%d')
    
    filtered_commits = [c for c in commits if c['type'] not in exclude_types]
    
    features = [c for c in filtered_commits if c['type'] == 'feat']
    fixes = [c for c in filtered_commits if c['type'] == 'fix']
    breaking = []
    for c in filtered_commits:
        breaking.extend(c['breaking_changes'])
    
    lines = []
    lines.append(f'## [{version}] - {date}')
    lines.append('')
    
    if breaking:
        lines.append('### BREAKING CHANGES')
        lines.append('')
        for bc in breaking:
            lines.append(f'- {bc}')
        lines.append('')
    
    if features:
        lines.append('### Features')
        lines.append('')
        for feat in features:
            scope = f"**{feat['scope']}:** " if feat['scope'] else ''
            lines.append(f'- {scope}{feat["subject"]}')
        lines.append('')
    
    if fixes:
        lines.append('### Bug Fixes')
        lines.append('')
        for fix in fixes:
            scope = f"**{fix['scope']}:** " if fix['scope'] else ''
            lines.append(f'- {scope}{fix["subject"]}')
        lines.append('')
    
    return '\n'.join(lines)


def update_version_in_files(new_version: str, dry_run: bool = False) -> List[str]:
    updated_files = []
    
    if os.path.exists('package.json'):
        with open('package.json', 'r') as f:
            data = json.load(f)
        data['version'] = new_version
        if not dry_run:
            with open('package.json', 'w') as f:
                json.dump(data, f, indent=2)
        updated_files.append('package.json')
    
    if os.path.exists('pyproject.toml'):
        with open('pyproject.toml', 'r') as f:
            content = f.read()
        new_content = re.sub(
            r'version\s*=\s*["\'][^"\']+["\']',
            f'version = "{new_version}"',
            content
        )
        if not dry_run:
            with open('pyproject.toml', 'w') as f:
                f.write(new_content)
        updated_files.append('pyproject.toml')
    
    return updated_files


def write_changelog(content: str, dry_run: bool = False) -> None:
    changelog_path = 'CHANGELOG.md'
    existing_content = ''
    
    if os.path.exists(changelog_path):
        with open(changelog_path, 'r') as f:
            existing_content = f.read()
    
    header = '# Changelog\n\n'
    if existing_content.startswith('# Changelog'):
        existing_content = existing_content[len(header):]
    
    new_content = header + content + '\n' + existing_content
    
    if not dry_run:
        with open(changelog_path, 'w') as f:
            f.write(new_content)


def create_git_tag(version: str, dry_run: bool = False) -> None:
    tag_name = f'v{version}'
    if dry_run:
        print(f'Would create tag: {tag_name}')
        return
    
    run_git_command(['tag', tag_name])
    print(f'Created tag: {tag_name}')


def main():
    parser = argparse.ArgumentParser(description='Generate changelog from conventional commits')
    parser.add_argument('--since', help='Starting tag/commit to generate changelog from')
    parser.add_argument('--dry-run', action='store_true', help='Preview changes without modifying files')
    parser.add_argument('--exclude', default='', help='Comma-separated list of commit types to exclude')
    parser.add_argument('--release-as', help='Specify version manually')
    
    args = parser.parse_args()
    
    exclude_types = [t.strip() for t in args.exclude.split(',') if t.strip()]
    
    print('Fetching git log...')
    git_log = get_git_log(args.since)
    
    print('Parsing commits...')
    commits = parse_commits(git_log)
    
    if not commits:
        print('No conventional commits found.')
        return
    
    print(f'Found {len(commits)} conventional commits.')
    
    current_version = get_current_version()
    print(f'Current version: {current_version}')
    
    if args.release_as:
        next_version = args.release_as
    else:
        next_version = calculate_next_version(current_version, commits)
    
    print(f'Next version: {next_version}')
    
    if next_version == current_version:
        print('No version bump needed.')
        return
    
    changelog_content = generate_changelog_content(next_version, commits, exclude_types)
    
    print('\n--- CHANGELOG Preview ---')
    print(changelog_content)
    print('--- End Preview ---\n')
    
    if args.dry_run:
        print('Dry run mode: no changes will be made.')
        return
    
    print('Updating version files...')
    updated = update_version_in_files(next_version)
    for f in updated:
        print(f'Updated {f}')
    
    print('Writing CHANGELOG.md...')
    write_changelog(changelog_content)
    
    print('Creating git tag...')
    create_git_tag(next_version)
    
    print(f'\nSuccessfully released version {next_version}!')


if __name__ == '__main__':
    main()

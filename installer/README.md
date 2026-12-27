# Reels Studio for Windows x64

**[Download ReelsStudioSetup.exe](https://github.com/keshavDixit0511/video-editing-engine-ai/raw/refs/heads/main/installer/ReelsStudioSetup.exe)** and run it. Installation starts automatically. The application is unsigned. Read the [Windows setup guide](../README.md#install-on-windows) for requirements, launch and recovery instructions.

## What the installer does

- The executable contains the desktop editor, command-line tools, templates, documentation and a sample photo. The explicit list in [Build.ps1](Build.ps1) excludes development caches, local projects, credentials and exported videos.
- [Setup.cs](Setup.cs) displays progress, cancellation, retry and launch controls. [Install.cs](Install.cs) performs the same installation steps for the GUI and the isolated test. It writes into `%LOCALAPPDATA%\ReelsStudio` and adds a desktop shortcut. Installation checks run before the shortcut is created. An existing installation uses its own folder marker. Setup stops if an unrelated nonempty folder occupies the target path.
- Setup checks the SHA-256 digests of the pinned [uv](https://github.com/astral-sh/uv/releases/tag/0.13.14), [FFmpeg](https://github.com/GyanD/codexffmpeg/releases/tag/9.0.2) and [Node.js](https://nodejs.org/dist/v24.24.0/) distributions. If the necessary Visual C++ runtime files are missing, it also checks and runs a pinned [Microsoft x64 redistributable](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist?view=msvc-170). Windows may request administrator approval for that Microsoft component.
- [uv](https://docs.astral.sh/uv/concepts/python-versions/) provisions a private CPython 3.11.18 and installs the project's Python dependencies. npm uses the checked-in package lock. Hyperframes finds or downloads a rendering browser. The editor downloads and verifies its vision models, loads Faster Whisper small and Whisper base, and runs `engine.py doctor` and `studio.py --check`.
- The installation uses the normal Python, npm, Hugging Face, Google, GitHub and OpenAI download services. Browser and package caches may be shared with other projects under your Windows account. The tool directories are added to the editor's own process environment. Setup does not edit the system PATH.
- Closing a running installation requests a safe stop. A package manager already running may take time to finish. The local `setup.log` can include account paths. Review it before sharing.

## Build and verify

For maintainers only. Use PowerShell 7 on Windows x64 with the .NET Framework 4.8 compiler installed. Run from the repository root.

```powershell
.\installer\Build.ps1 -TestBuild
& ".\.work\windows-setup\Verify.exe"
```

This creates a separate installation in `.work\windows-setup\Test Install` and a shortcut inside `.work\windows-setup`. It needs internet access and exercises the same download and health checks as Setup. Like the normal installer, it can request the Microsoft prerequisite if missing. Run it again to test a repair. It also verifies path traversal rejection.

```powershell
.\installer\Build.ps1
Get-FileHash -Algorithm SHA256 .\installer\ReelsStudioSetup.exe
```

Publish the new [executable](ReelsStudioSetup.exe) and [checksum](ReelsStudioSetup.exe.sha256) together whenever the application or installer changes. The executable embeds a snapshot of the files at build time. The build does not sign the executable. A checksum checks for differences from the published file and cannot establish publisher identity.

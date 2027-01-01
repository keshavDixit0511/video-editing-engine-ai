# Reels Studio for Windows x64

**[Download ReelsStudioSetup.exe](https://github.com/keshavDixit0511/video-editing-engine-ai/raw/refs/heads/main/installer/ReelsStudioSetup.exe)** and run it. Installation starts automatically. The application is unsigned. Read the [Windows setup guide](../README.md#install-on-windows) for requirements, launch and recovery instructions.

## What the installer does

- The executable contains the desktop editor, command-line tools, templates, documentation and a sample photo. The shared [application file list](../studio-files.txt) excludes development caches, local projects, credentials and exported videos. The portable guide includes all eight screenshots, so setup skips the separate PNG copies kept for GitHub.
- [Setup.cs](Setup.cs) displays progress, cancellation, retry and launch controls. [Install.cs](Install.cs) performs the same installation steps for the GUI and the isolated test. It writes into `%LOCALAPPDATA%\ReelsStudio` and adds a desktop shortcut. Installation checks run before the shortcut is created. An existing installation uses its own folder marker. Setup stops if an unrelated nonempty folder occupies the target path.
- Setup checks the SHA-256 digests of the pinned [uv](https://github.com/astral-sh/uv/releases/tag/0.13.14), [FFmpeg](https://github.com/GyanD/codexffmpeg/releases/tag/9.0.2) and [Node.js](https://nodejs.org/dist/v24.24.0/) distributions. If the necessary Visual C++ runtime files are missing, it also checks and runs a pinned [Microsoft x64 redistributable](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist?view=msvc-170). Windows may request administrator approval for that Microsoft component.
- [uv](https://docs.astral.sh/uv/concepts/python-versions/) provisions a private CPython 3.11.18 and installs the project's Python dependencies. npm uses the checked-in package lock. Hyperframes finds or downloads a rendering browser. The editor downloads and verifies its vision models, loads the multilingual Faster Whisper small model on CPU, and runs `engine.py doctor --download-speech` and `studio.py --check`.
- The installation uses the normal Python, npm, Hugging Face, Google and GitHub download services. Browser and package caches may be shared with other projects under your Windows account. The tool directories are added to the editor's own process environment. Setup does not edit the system PATH.
- Closing a running installation requests a safe stop. A package manager already running may take time to finish. The local `setup.log` can include account paths. Review it before sharing.

## Publisher signing

The current public installer is unsigned. Signing requires a Windows-trusted **code-signing** certificate after publisher identity verification. Use a provider whose token or key service supports signing through the Windows certificate store. A self-signed certificate cannot establish public trust. [Microsoft explains the available signing options](https://learn.microsoft.com/windows/apps/package-and-deploy/code-signing-options) and [why SmartScreen can still warn about a signed download](https://learn.microsoft.com/windows/apps/package-and-deploy/smartscreen-reputation).

### Enable signing for a release

1. Complete identity verification with the provider and connect the certificate to the Windows personal certificate store. Keep the private key, PIN and credentials out of Git. On the signing machine, use PowerShell 7 to identify the public fingerprint.

   ```powershell
   Get-ChildItem Cert:\CurrentUser\My,Cert:\LocalMachine\My -CodeSigningCert |
     Select-Object Subject,NotAfter,HasPrivateKey,@{Name='Fingerprint';Expression={$_.GetCertHashString('SHA256')}}
   ```

2. In [studio_update.py](../studio_update.py), set `PUBLISHER` to the uppercase 64-character fingerprint in quotes. Set `RELEASE` to 1 for the first signed build. Increase it for every subsequent signed release. Review and test the full source before signing.
3. From the repository root, run the following. Use the provider's Authenticode timestamp URL supported by [Set-AuthenticodeSignature](https://learn.microsoft.com/powershell/module/microsoft.powershell.security/set-authenticodesignature). This build uses the Windows Authenticode timestamp protocol over HTTP.

   ```powershell
   $timestamp = Read-Host 'Provider Authenticode timestamp URL'
   .\installer\Build.ps1 -Sign -TimestampServer $timestamp
   Get-AuthenticodeSignature .\installer\ReelsStudioSetup.exe, .\installer\ReelsStudioUpdate.ps1 |
     Select-Object Path,Status,SignerCertificate,TimeStamperCertificate
   ```

4. Require a successful build and two **Valid** results with the intended publisher and timestamp. Commit the exact tested source, signed EXE, checksum and signed `installer/ReelsStudioUpdate.ps1` in one push. Keep the manifest byte-for-byte intact. It contains a signed comment covering the application file names and SHA-256 hashes. Studio checks it as data without executing it.

Once enabled, **sign every application release before pushing**. Clients reject missing or mismatched signatures before queuing and again before installation. A new certificate needs a planned trust transition before the old certificate expires. The current verifier pins the exact certificate. This covers managed application files, leaving external package downloads under their own verification mechanisms.

The first signed version is a trust transition. Existing unsigned installations still rely on GitHub to obtain the first verifier. For independently verified setup, inspect the new EXE's Digital Signatures tab and install into a fresh location after backing up the old installation. Rerunning Setup on an existing installation uses the existing update path.

## Publishing updates

Studio 3.2 adds an optional stable-only setting. Existing installations default to main. After testing a stable candidate, publish that exact tested commit on a fast-forward-only stable branch. Clients on stable wait while their installed revision is newer. Keep the branches on one ancestry chain. Do not point stable at an untested preview.

1. Test changes with `.venv\Scripts\python.exe -m unittest discover` and `.venv\Scripts\python.exe studio.py --check`. For new or removed application files, update [studio-files.txt](../studio-files.txt). Keep paths relative, one per line with forward slashes. The installer and updater both restrict accepted paths. Existing clients must understand new path types before they can download those files.
2. Push the tested changes to `main`. Before signing is enabled, normal editor updates need no installer rebuild, release, GitHub Action or client credentials. For signed releases, follow the signing steps above. Keep the repository public and preserve branch history. If you need to undo a push, use a new revert commit.
3. On a test installation, choose **Updates → Check now**. Save any work, restart Studio and confirm the short commit ID under **Updates**. A push outside the application list only advances the recorded revision.

[studio_update.py](../studio_update.py) reads the public GitHub API, checks the repository ID and ancestry, then verifies downloads against blobs in the selected commit's tree. Protect write access to `main`. Anyone who can change this branch can ship executable code. The current unsigned channel relies on repository access controls. Configuring a publisher adds an independent signature check. Network failures and API limits delay checks. The updater never runs on a source checkout.

The Windows launcher serializes editing and updates using `.setup.lock`. It checks for local changes, backs up affected files and journals replacements before running the bundled tests and launch checks. An interrupted replacement is recovered on the next launch. The **Log** button opens `.updates\updates.log`. Existing installs of version 1.0 need [Setup](ReelsStudioSetup.exe) once to enable this launcher.

Dependency changes use separate Python or Node environments under `.updates` to preserve rollback. Changes to `vision_setup.py` run model setup again. Keep the bundled Python, Node.js and FFmpeg versions compatible with new editor code. Changes to those runtimes or the installer itself require a refreshed setup and an explicit migration step. Keep each managed file below 16 MiB and each incremental download below 64 MiB.

## Build and verify

For maintainers only. Use PowerShell 7 on Windows x64 with the .NET Framework 4.8 compiler installed. Run from the repository root.

```powershell
.\installer\Build.ps1 -TestBuild
& ".\.work\windows-setup\Verify.exe"
```

This creates a separate installation in `.work\windows-setup\Test Install` and a shortcut inside `.work\windows-setup`. It needs internet access and exercises the same download and health checks as Setup. Like the normal installer, it can request the Microsoft prerequisite if missing. Run it again to test the update check. It also verifies path traversal rejection.

```powershell
.\installer\Build.ps1
Get-FileHash -Algorithm SHA256 .\installer\ReelsStudioSetup.exe
```

Publish the new [executable](ReelsStudioSetup.exe) and [checksum](ReelsStudioSetup.exe.sha256) together when changing Setup or refreshing the snapshot for first-time users. The executable embeds a snapshot of the files at build time. Use the signing procedure above for a signed production build. A checksum checks for differences from the published file and cannot establish publisher identity.

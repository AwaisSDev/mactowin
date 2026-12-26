# Gives this Windows computer, which has no graphics card (a test machine), a Vulkan device: Mesa's lavapipe, which computes on the
# processor. Dot-source it: it changes the PATH. Needs GH_TOKEN (for gh), 7-Zip and administrator rights.
New-Item -ItemType Directory -Force vk | Out-Null
gh release download --repo pal1000/mesa-dist-win --pattern "mesa3d-*-release-msvc.7z" -D vk
7z x (Get-ChildItem vk\mesa3d-*.7z)[0].FullName -ovk\mesa -y | Out-Null
curl.exe -sSL -o vk\rt.zip "https://sdk.lunarg.com/sdk/download/latest/windows/vulkan-runtime-components.zip"
Expand-Archive vk\rt.zip vk\rt -Force
Copy-Item (Get-ChildItem vk\rt -Recurse -Filter vulkan-1.dll | Where-Object { $_.FullName -match '\\x64\\' })[0].FullName vk\
# an elevated process's Vulkan loader ignores VK_DRIVER_FILES: register lavapipe as Mesa's installer does
$icd = (Get-ChildItem vk\mesa -Recurse -Filter "lvp_icd.x86_64.json" | Where-Object { $_.FullName -match '\\x64\\' })[0].FullName
New-Item -Path "HKLM:\SOFTWARE\Khronos\Vulkan\Drivers" -Force | Out-Null
New-ItemProperty -Path "HKLM:\SOFTWARE\Khronos\Vulkan\Drivers" -Name $icd -Value 0 -PropertyType DWord -Force | Out-Null
Write-Host "lavapipe: $icd"
$env:PATH = "$((Resolve-Path vk).Path);$env:PATH"

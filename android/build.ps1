[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$JdkHome,
    [Parameter(Mandatory)][string]$AndroidJar,
    [Parameter(Mandatory)][string]$BuildTools,
    [string]$OutputFile = (Join-Path $PSScriptRoot 'dist/landqa-1.0.0.apk')
)

$ErrorActionPreference = 'Stop'
$app = Join-Path $PSScriptRoot 'app/src/main'
$java = Join-Path $JdkHome 'bin/java.exe'
$javac = Join-Path $JdkHome 'bin/javac.exe'
$keytool = Join-Path $JdkHome 'bin/keytool.exe'
$aapt = Join-Path $BuildTools 'aapt2.exe'
$align = Join-Path $BuildTools 'zipalign.exe'
$r8 = Join-Path $BuildTools 'lib/d8.jar'
$signer = Join-Path $BuildTools 'lib/apksigner.jar'
$manifest = Join-Path $app 'AndroidManifest.xml'

foreach ($file in @($java, $javac, $keytool, $aapt, $align, $r8, $signer, $AndroidJar, $manifest)) {
    if (-not (Test-Path -LiteralPath $file -PathType Leaf)) {
        throw "Required Android build file not found: $file"
    }
}

function Invoke-BuildTool {
    param([string]$File, [string[]]$Arguments)
    & $File @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "$(Split-Path -Leaf $File) failed with exit code $LASTEXITCODE"
    }
}

[xml]$manifestXml = Get-Content -LiteralPath $manifest -Raw -Encoding UTF8
$minSdk = $manifestXml.manifest.'uses-sdk'.GetAttribute(
    'minSdkVersion', 'http://schemas.android.com/apk/res/android'
)
$scratchParent = [IO.Path]::GetFullPath([IO.Path]::GetTempPath())
$scratch = Join-Path $scratchParent ("landqa-apk-" + [guid]::NewGuid())
$classes = Join-Path $scratch 'classes'
$dex = Join-Path $scratch 'dex'
$generated = Join-Path $scratch 'generated'
$compiled = Join-Path $scratch 'resources.zip'
$unsigned = Join-Path $scratch 'unsigned.apk'
$aligned = Join-Path $scratch 'aligned.apk'
$signed = Join-Path $scratch 'landqa.apk'

# This signing key stays in ignored local data so future builds can update the same app.
$signingDir = Join-Path (Split-Path -Parent $PSScriptRoot) '.local-data/android-signing'
$key = Join-Path $signingDir 'landqa-release.p12'
$passwordFile = Join-Path $signingDir 'password.dpapi'
$previousPassword = $env:LANDQA_APK_KEY_PASSWORD
New-Item -ItemType Directory -Path $classes, $dex, $generated | Out-Null

try {
    Invoke-BuildTool $aapt @('compile', '--dir', (Join-Path $app 'res'), '-o', $compiled)
    Invoke-BuildTool $aapt @('link', '-I', $AndroidJar, '--manifest', $manifest,
        '--java', $generated, '-o', $unsigned, $compiled)

    $sources = @(Get-ChildItem -LiteralPath @((Join-Path $app 'java'), $generated) -Recurse -Filter '*.java' -File |
        ForEach-Object FullName)
    Invoke-BuildTool $javac (@('--release', '8', '-encoding', 'UTF-8', '-classpath', $AndroidJar, '-d', $classes) + $sources)
    $bytecode = @(Get-ChildItem -LiteralPath $classes -Recurse -Filter '*.class' -File | ForEach-Object FullName)
    Invoke-BuildTool $java (@('-cp', $r8, 'com.android.tools.r8.D8', '--min-api', $minSdk,
        '--lib', $AndroidJar, '--output', $dex) + $bytecode)

    $apk = [IO.Compression.ZipFile]::Open($unsigned, [IO.Compression.ZipArchiveMode]::Update)
    try {
        [IO.Compression.ZipFileExtensions]::CreateEntryFromFile(
            $apk, (Join-Path $dex 'classes.dex'), 'classes.dex', [IO.Compression.CompressionLevel]::Optimal
        ) | Out-Null
    } finally {
        $apk.Dispose()
    }
    Invoke-BuildTool $align @('-f', '4', $unsigned, $aligned)

    New-Item -ItemType Directory -Path $signingDir -Force | Out-Null
    if (-not (Test-Path -LiteralPath $passwordFile -PathType Leaf)) {
        if (Test-Path -LiteralPath $key) {
            throw 'The existing Android signing key needs its original password file.'
        }
        $password = [Convert]::ToBase64String([Security.Cryptography.RandomNumberGenerator]::GetBytes(32))
        ConvertTo-SecureString $password -AsPlainText -Force | ConvertFrom-SecureString |
            Set-Content -LiteralPath $passwordFile -Encoding ascii
    }
    $protected = (Get-Content -LiteralPath $passwordFile -Raw).Trim() | ConvertTo-SecureString
    $env:LANDQA_APK_KEY_PASSWORD = [Net.NetworkCredential]::new('', $protected).Password
    if (-not (Test-Path -LiteralPath $key -PathType Leaf)) {
        Invoke-BuildTool $keytool @('-genkeypair', '-alias', 'landqa-release', '-keystore', $key,
            '-storetype', 'PKCS12', '-storepass:env', 'LANDQA_APK_KEY_PASSWORD', '-keypass:env',
            'LANDQA_APK_KEY_PASSWORD', '-keyalg', 'RSA', '-keysize', '3072', '-validity', '10000',
            '-dname', 'CN=LandQA Android Release')
    }
    Invoke-BuildTool $java @('-jar', $signer, 'sign', '--ks', $key, '--ks-key-alias', 'landqa-release',
        '--ks-pass', 'env:LANDQA_APK_KEY_PASSWORD', '--out', $signed, $aligned)
    Invoke-BuildTool $java @('-jar', $signer, 'verify', '--verbose', '--print-certs', $signed)
    Invoke-BuildTool $align @('-c', '4', $signed)
    Invoke-BuildTool $aapt @('dump', 'badging', $signed)

    $output = [IO.Path]::GetFullPath($OutputFile)
    New-Item -ItemType Directory -Path (Split-Path -Parent $output) -Force | Out-Null
    Copy-Item -LiteralPath $signed -Destination $output
    Get-FileHash -LiteralPath $output -Algorithm SHA256
} finally {
    $env:LANDQA_APK_KEY_PASSWORD = $previousPassword
    $resolvedScratch = Get-Item -LiteralPath $scratch -ErrorAction SilentlyContinue
    if ($resolvedScratch -and $resolvedScratch.Name -like 'landqa-apk-*' -and
            $resolvedScratch.Parent.FullName.TrimEnd('\') -eq $scratchParent.TrimEnd('\')) {
        Remove-Item -LiteralPath $resolvedScratch.FullName -Recurse -Force
    }
}

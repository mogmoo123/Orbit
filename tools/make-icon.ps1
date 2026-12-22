# Rebuild the Windows tray and installable app icons from the geometry of public/orbit.svg.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
$public = Join-Path (Split-Path -Parent $PSScriptRoot) 'public'
$mint = [System.Drawing.ColorTranslator]::FromHtml('#5de0b8')
$charcoal = [System.Drawing.ColorTranslator]::FromHtml('#11141a')

function New-OrbitIconPng {
    param([int]$Size, [switch]$Maskable)
    # Keep the entire mark inside the central 80% circle for Android adaptive icons.
    $span = if ($Maskable) { 57.0 } else { 43.0 }
    $side = $Size * 4
    $bitmap = [System.Drawing.Bitmap]::new($side, $side)
    $graphics = [System.Drawing.Graphics]::FromImage($bitmap)
    $ring = [System.Drawing.Pen]::new($mint, 3.0)
    $orbit = [System.Drawing.Pen]::new($mint, 2.4)
    $dot = [System.Drawing.SolidBrush]::new($mint)
    $icon = [System.Drawing.Bitmap]::new($Size, $Size)
    $scaled = [System.Drawing.Graphics]::FromImage($icon)
    $stream = [System.IO.MemoryStream]::new()
    try {
        $graphics.Clear($charcoal)
        $graphics.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
        $graphics.TranslateTransform($side / 2.0, $side / 2.0)
        $graphics.ScaleTransform($side / $span, $side / $span)
        $graphics.RotateTransform(-38.0)
        $graphics.DrawEllipse($ring, [single]-13.9, -13.9, 27.8, 27.8)
        $graphics.DrawEllipse($orbit, [single]-21.2, -6.3, 42.4, 12.6)
        $graphics.RotateTransform(38.0)
        $graphics.FillEllipse($dot, [single]-3.0, -3.0, 6.0, 6.0)
        $graphics.FillEllipse($dot, [single]7.9, -11.6, 6.8, 6.8)
        $graphics.Flush()

        $scaled.Clear($charcoal)
        $scaled.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
        $scaled.PixelOffsetMode = [System.Drawing.Drawing2D.PixelOffsetMode]::HighQuality
        $scaled.DrawImage($bitmap, 0, 0, $Size, $Size)
        $icon.Save($stream, [System.Drawing.Imaging.ImageFormat]::Png)
        return ,$stream.ToArray()
    } finally {
        $stream.Dispose()
        $scaled.Dispose()
        $icon.Dispose()
        $dot.Dispose()
        $ring.Dispose()
        $orbit.Dispose()
        $graphics.Dispose()
        $bitmap.Dispose()
    }
}

foreach ($size in 192, 512) {
    [System.IO.File]::WriteAllBytes((Join-Path $public "icon-$size.png"), (New-OrbitIconPng $size -Maskable))
}

# ICONDIR and one ICONDIRENTRY per resolution, followed by the PNG frames.
$sizes = @(16, 20, 24, 32, 40, 48, 64, 128, 256)
$frames = [System.Collections.Generic.List[byte[]]]::new()
foreach ($size in $sizes) { $frames.Add((New-OrbitIconPng $size)) }
$writer = [System.IO.BinaryWriter]::new([System.IO.File]::Create((Join-Path $public 'orbit.ico')))
try {
    $writer.Write([uint16]0)
    $writer.Write([uint16]1)
    $writer.Write([uint16]$sizes.Count)
    $offset = 6 + 16 * $sizes.Count
    for ($i = 0; $i -lt $sizes.Count; $i++) {
        $width = [byte]($sizes[$i] % 256)
        $writer.Write($width)
        $writer.Write($width)
        $writer.Write([uint16]0)
        $writer.Write([uint16]1)
        $writer.Write([uint16]32)
        $writer.Write([uint32]$frames[$i].Length)
        $writer.Write([uint32]$offset)
        $offset += $frames[$i].Length
    }
    foreach ($frame in $frames) { $writer.Write($frame) }
} finally {
    $writer.Dispose()
}

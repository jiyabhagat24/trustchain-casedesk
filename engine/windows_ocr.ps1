param([Parameter(Mandatory=$true)][string]$Directory)

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
$null = [Windows.Storage.Streams.IRandomAccessStreamWithContentType, Windows.Storage.Streams, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrResult, Windows.Foundation, ContentType=WindowsRuntime]
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethodDefinition -and $_.GetParameters().Count -eq 1 `
        -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
} | Select-Object -First 1

function Get-AsyncResult($Operation, [Type]$ResultType) {
    $task = $asTask.MakeGenericMethod($ResultType).Invoke($null, @($Operation))
    $task.GetAwaiter().GetResult()
}

$language = [Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages |
    Where-Object { $_.LanguageTag -like 'en-*' } | Select-Object -First 1
$output = @()
if ($language) {
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($language)
    if ($engine) {
        $output = @(foreach ($image in Get-ChildItem -LiteralPath $Directory -Filter '*.png' -File) {
            $page = [int]$image.BaseName
            $file = Get-AsyncResult ([Windows.Storage.StorageFile]::GetFileFromPathAsync($image.FullName)) ([Windows.Storage.StorageFile])
            $stream = Get-AsyncResult ($file.OpenReadAsync()) ([Windows.Storage.Streams.IRandomAccessStreamWithContentType])
            try {
                $decoder = Get-AsyncResult ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
                $bitmap = Get-AsyncResult ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
                try {
                    $result = Get-AsyncResult ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
                    $blocks = @(foreach ($line in $result.Lines) {
                        if (!$line.Text.Trim() -or !$line.Words.Count) { continue }
                        $x0 = $bitmap.PixelWidth
                        $y0 = $bitmap.PixelHeight
                        $x1 = 0
                        $y1 = 0
                        foreach ($word in $line.Words) {
                            $rect = $word.BoundingRect
                            $x0 = [Math]::Min([double]$x0, $rect.X)
                            $y0 = [Math]::Min([double]$y0, $rect.Y)
                            $x1 = [Math]::Max([double]$x1, $rect.X + $rect.Width)
                            $y1 = [Math]::Max([double]$y1, $rect.Y + $rect.Height)
                        }
                        @{ page = $page; text = $line.Text; bbox = @(
                            $x0 / $bitmap.PixelWidth; $y0 / $bitmap.PixelHeight;
                            $x1 / $bitmap.PixelWidth; $y1 / $bitmap.PixelHeight
                        ) }
                    })
                    @{ page = $page; blocks = $blocks }
                } finally { $bitmap.Dispose() }
            } finally { $stream.Dispose() }
        })
    }
}
ConvertTo-Json -InputObject $output -Depth 6 -Compress

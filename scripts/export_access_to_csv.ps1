param(
    [Parameter(Mandatory = $true)]
    [string]$AccessPath,

    [Parameter(Mandatory = $true)]
    [string]$OutDir
)

$ErrorActionPreference = 'Stop'

if (-not (Test-Path -LiteralPath $AccessPath)) {
    throw "Access database not found: $AccessPath"
}

New-Item -ItemType Directory -Force -Path $OutDir | Out-Null

$connection = New-Object -ComObject ADODB.Connection
$connection.Open("Provider=Microsoft.ACE.OLEDB.12.0;Data Source=$AccessPath")

$tables = @(
    'Questions',
    'AnswerOptions',
    'Sources',
    'QuestionSources',
    'Attempts',
    'ImportQuestionsRaw'
)

foreach ($table in $tables) {
    $recordset = New-Object -ComObject ADODB.Recordset
    $recordset.Open("SELECT * FROM [$table]", $connection)
    $rows = @()

    while (-not $recordset.EOF) {
        $row = [ordered]@{}
        for ($i = 0; $i -lt $recordset.Fields.Count; $i++) {
            $field = $recordset.Fields.Item($i)
            $row[$field.Name] = $field.Value
        }
        $rows += [pscustomobject]$row
        $recordset.MoveNext()
    }

    $recordset.Close()
    $rows | Export-Csv -LiteralPath (Join-Path $OutDir "$table.csv") -NoTypeInformation -Encoding UTF8
}

$connection.Close()
Write-Output "exported=$($tables.Count)"

using System.Text.Json;
using PlcMcp.Common.Contract;
using Xunit.Abstractions;

namespace PlcMcp.Logix.Tests;

/// <summary>
/// TESIS-TASK-C5-TRADUCTORES, platform: Studio 5000 V38 imports the L5X of every valid
/// <c>ladder_block</c> fixture as an AOI and the project compiles. Run by hand:
/// <c>dotnet test servers/logix/PlcMcp.Logix.Tests -p:VSTestTestCaseFilter="FullyQualifiedName~C5Translator"</c>.
/// </summary>
[Trait("Category", "Platform")]
public class LogixC5TranslatorPlatformTests(ITestOutputHelper output)
{
    [Fact]
    public async Task C5Translator_EveryValidFixtureIsImportedAndCompilesInStudio5000()
    {
        await using var tools = LogixTools.CreateDefault(Console.Error.WriteLine);
        Directory.CreateDirectory(LogixPlatformTests.Work);
        var input = LogixPlatformTests.FixtureInput();
        input.ProjectModel.ProjectName = "C5_Traductor";
        input.WorkDir = LogixPlatformTests.Work;
        string project;
        using (var arguments = JsonDocument.Parse(ContractJson.Serialize(input)))
        {
            var created = ContractJson.Deserialize<CreateProjectResult>(await tools.CreateProjectAsync(arguments.RootElement));
            Assert.Empty(created.Errors);
            project = created.ProjectPath!;
        }

        var writer = new L5xLadderWriter();
        var failures = new List<string>();
        var fixtures = Directory.GetFiles(
            Path.Combine(LogixPlatformTests.RepoRoot(), "schemas", "fixtures", "ladder_block", "valid"), "*.json")
            .OrderBy(file => file, StringComparer.Ordinal).ToList();
        foreach (var file in fixtures)
        {
            var name = Path.GetFileNameWithoutExtension(file);
            var written = writer.Write(ContractJson.Deserialize<LadderBlock>(await File.ReadAllTextAsync(file)));
            Assert.Empty(written.Errors);
            await File.WriteAllTextAsync(Path.Combine(LogixPlatformTests.Work, "c5-traductor-" + name + ".L5X"), written.Text);
            var imported = await tools.Blocks.ImportAsync(L5xLadderWriter.ImportPath, written.Text!);
            output.WriteLine($"import {name} -> {(imported.Ok ? "ok" : imported.OriginalMessage)}");
            if (!imported.Ok)
            {
                failures.Add($"import {name}: {imported.OriginalMessage}");
                continue;
            }
            // Studio 5000 reports one error per build and no location: building after each
            // import tells which block the error belongs to.
            using var arguments = JsonDocument.Parse(ContractJson.Serialize(new CompileProjectInput { ProjectPath = project }));
            var json = await tools.CompileProjectAsync(arguments.RootElement);
            output.WriteLine($"compile after {name} -> {json}");
            if (!ContractJson.Deserialize<CompileProjectResult>(json).Success)
            {
                failures.Add($"compile after {name}: {json}");
            }
        }

        var exported = await tools.Blocks.ExportAsync(L5xLadderWriter.ImportPath + "/AddOnInstructionDefinition[@Name='Todas_Las_Instrucciones']");
        await File.WriteAllTextAsync(Path.Combine(LogixPlatformTests.Work, "c5-traductor-exportado.L5X"), exported);
        Assert.Empty(failures);
    }
}

using System.Text.Json;
using PlcMcp.Common;
using PlcMcp.Common.Contract;
using Xunit.Abstractions;

namespace PlcMcp.Logix.Tests;

/// <summary>
/// TESIS-TASK-CONSOLA-CONVERSACION, platform: needs Studio 5000 V38 and the Logix Designer SDK.
/// Run by hand:
/// <c>dotnet test servers/logix/PlcMcp.Logix.Tests -p:VSTestTestCaseFilter="FullyQualifiedName~LogixCloseProjectPlatformTests"</c>.
/// </summary>
[Trait("Category", "Platform")]
public class LogixCloseProjectPlatformTests(ITestOutputHelper output)
{
    private async Task<T> CallAsync<T>(string label, Func<JsonElement, Task<string>> tool, object input)
    {
        using var arguments = JsonDocument.Parse(ContractJson.Serialize(input));
        var json = await tool(arguments.RootElement);
        output.WriteLine(label + " -> " + json);
        return ContractJson.Deserialize<T>(json);
    }

    /// <summary>Whether another program can take the file for itself, as Studio 5000 does to open it.</summary>
    private static bool CanBeTaken(string path)
    {
        try
        {
            using var stream = new FileStream(path, FileMode.Open, FileAccess.ReadWrite, FileShare.None);
            return true;
        }
        catch (IOException)
        {
            return false;
        }
    }

    [Fact]
    public async Task GivenAProjectTheServerHolds_WhenItIsClosed_ThenTheFileIsFreeAndTheServerCanOpenItAgain()
    {
        var work = Path.Combine(LogixPlatformTests.Work, "cierre");
        Directory.CreateDirectory(work);
        var input = LogixPlatformTests.FixtureInput();
        input.ProjectModel.ProjectName = "Cierre_01";
        input.WorkDir = work;
        var close = new CloseProjectInput { Platform = Platforms.Logix };
        await using var tools = LogixTools.CreateDefault(Console.Error.WriteLine);

        // Before any project: nothing to close, and that is not an error.
        var nothing = await CallAsync<CloseProjectResult>("close_project (nothing open)", tools.CloseProjectAsync, close);
        Assert.False(nothing.Closed);
        Assert.Null(nothing.ProjectPath);
        Assert.Empty(nothing.Errors);

        var created = await CallAsync<CreateProjectResult>("create_project", tools.CreateProjectAsync, input);
        Assert.Empty(created.Errors);
        var project = created.ProjectPath!;
        var compiled = await CallAsync<CompileProjectResult>("compile_project", tools.CompileProjectAsync, new CompileProjectInput { ProjectPath = project });
        Assert.True(compiled.Success);

        // A measurement, not a requirement: whether the SDK holds the file while the project is open.
        output.WriteLine("file can be taken while the server holds the project: " + CanBeTaken(project));

        var closed = await CallAsync<CloseProjectResult>("close_project", tools.CloseProjectAsync, close);
        Assert.True(closed.Closed);
        Assert.Equal(project, closed.ProjectPath);
        Assert.Empty(closed.Errors);
        Assert.True(CanBeTaken(project), "the project file is still held after close_project");

        // Closing twice closes nothing the second time.
        var again = await CallAsync<CloseProjectResult>("close_project (again)", tools.CloseProjectAsync, close);
        Assert.False(again.Closed);
        Assert.Empty(again.Errors);

        // The next request opens the project again in the same server.
        var listed = await CallAsync<ListBlocksResult>(
            "list_blocks (after the release)", tools.ListBlocksAsync, new ListBlocksInput { Platform = Platforms.Logix, ProjectPath = project });
        Assert.Empty(listed.Errors);
        var recompiled = await CallAsync<CompileProjectResult>("compile_project (again)", tools.CompileProjectAsync, new CompileProjectInput { ProjectPath = project });
        Assert.True(recompiled.Success);
    }
}

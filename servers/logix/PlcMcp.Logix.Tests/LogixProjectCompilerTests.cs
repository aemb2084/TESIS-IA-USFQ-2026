using PlcMcp.Common.Contract;
using PlcMcp.Common.Session;

namespace PlcMcp.Logix.Tests;

/// <summary>TESIS-TASK-C3-COMPILAR: compile_project of mcp-logix against a simulated engine.</summary>
public sealed class LogixProjectCompilerTests : IDisposable
{
    private readonly string _project = Path.Combine(Path.GetTempPath(), "plcmcp-" + Guid.NewGuid().ToString("N") + ".ACD");
    private readonly List<string> _states = [];
    private readonly List<string> _log = [];

    public LogixProjectCompilerTests() => File.WriteAllText(_project, "x");

    public void Dispose() => File.Delete(_project);

    private sealed class FakeEngine : ILogixBuildEngine
    {
        public string? Opened { get; private set; }

        public string? BuildError { get; set; }

        public Task EnsureOpenAsync(string acdPath)
        {
            Opened = acdPath;
            return Task.CompletedTask;
        }

        public Task<LogixBuildOutput> BuildAsync() =>
            Task.FromResult(BuildError == null ? LogixBuildOutput.Success : LogixBuildOutput.Failed(BuildError));
    }

    private sealed class Scope(Action end) : IDisposable
    {
        public void Dispose() => end();
    }

    private LogixProjectCompiler Compiler(FakeEngine engine, bool connects = true) =>
        new(
            engine,
            async open =>
            {
                if (!connects)
                {
                    return new SessionOpenResult(false, 3, "No se pudo abrir la sesión con Studio 5000.");
                }
                await open();
                return new SessionOpenResult(true, 1, "");
            },
            state =>
            {
                _states.Add(state);
                return new Scope(() => _states.Add("end"));
            },
            _log.Add);

    private CompileProjectInput Input() => new() { ProjectPath = _project };

    [Fact]
    public async Task Scenario1_AProjectWithoutErrorsCompiles()
    {
        var engine = new FakeEngine();

        var result = await Compiler(engine).CompileAsync(Input());

        Assert.True(result.Success);
        Assert.Empty(result.Errors);
        Assert.Empty(result.Warnings);
        Assert.Equal(_project, engine.Opened);
        Assert.Equal(new[] { SessionStates.Compiling, "end" }, _states);
    }

    [Fact]
    public async Task TheSingleErrorStudio5000ReportsComesBackStructured()
    {
        var engine = new FakeEngine
        {
            BuildError = @"RxTAG_ALIAS_TARGET_NOT_FOUND - The target of this alias was not found. (C:\w\P.ACD)",
        };

        var result = await Compiler(engine).CompileAsync(Input());

        Assert.False(result.Success);
        var error = Assert.Single(result.Errors);
        Assert.Equal("logix", error.Platform);
        Assert.Equal(PlcErrorKind.Hardware, error.Kind);
        Assert.StartsWith("RxTAG_ALIAS_TARGET_NOT_FOUND", error.OriginalMessage);
    }

    [Fact]
    public async Task AProjectThatDoesNotExistIsAnErrorAndNothingIsOpened()
    {
        var engine = new FakeEngine();

        var result = await Compiler(engine).CompileAsync(new CompileProjectInput { ProjectPath = _project + ".missing" });

        Assert.False(result.Success);
        Assert.Contains("No existe", Assert.Single(result.Errors).Message);
        Assert.Null(engine.Opened);
    }

    [Fact]
    public async Task WhenTheSessionDoesNotOpenTheResultSaysSo()
    {
        var result = await Compiler(new FakeEngine(), connects: false).CompileAsync(Input());

        Assert.False(result.Success);
        Assert.Contains("Studio 5000", Assert.Single(result.Errors).Message);
        Assert.Empty(_states);
    }

    [Fact]
    public async Task TheLogNamesThePlatformAndTheToolWithTheElapsedTime()
    {
        await Compiler(new FakeEngine()).CompileAsync(Input());

        Assert.Contains(_log, line => line.StartsWith("[logix] compile_project:", StringComparison.Ordinal) && line.Contains(" s"));
    }
}

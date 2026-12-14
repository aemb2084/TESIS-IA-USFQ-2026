using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using PlcMcp.Common.Contract;
using PlcMcp.Common.Session;
using Xunit;

namespace PlcMcp.Tia.Tests
{
    /// <summary>TESIS-TASK-C3-COMPILAR: compile_project of mcp-tia against a simulated engine.</summary>
    public class TiaProjectCompilerTests : IDisposable
    {
        private readonly string _project = Path.Combine(Path.GetTempPath(), "plcmcp-" + Guid.NewGuid().ToString("N") + ".ap20");
        private readonly List<string> _states = new List<string>();
        private readonly List<string> _log = new List<string>();

        public TiaProjectCompilerTests() => File.WriteAllText(_project, "x");

        public void Dispose() => File.Delete(_project);

        private sealed class FakeEngine : ITiaCompilerEngine
        {
            public List<TiaCompilerMessage> Messages { get; } = new List<TiaCompilerMessage>();

            public string? Compiled { get; private set; }

            public Exception? Failure { get; set; }

            public IReadOnlyList<TiaCompilerMessage> Compile(string projectPath)
            {
                if (Failure != null)
                {
                    throw Failure;
                }
                Compiled = projectPath;
                return Messages;
            }
        }

        private sealed class Scope : IDisposable
        {
            private readonly Action _end;

            public Scope(Action end) => _end = end;

            public void Dispose() => _end();
        }

        private TiaProjectCompiler Compiler(FakeEngine engine, bool connects = true) =>
            new TiaProjectCompiler(
                engine,
                () => Task.FromResult(new SessionOpenResult(connects, 1, connects ? "" : "No se pudo abrir la sesión con TIA Portal.")),
                state =>
                {
                    _states.Add(state);
                    return new Scope(() => _states.Add("end"));
                },
                _log.Add);

        private CompileProjectInput Input() => new CompileProjectInput { ProjectPath = _project };

        [Fact]
        public async Task Scenario1_AProjectWithoutErrorsCompiles()
        {
            var engine = new FakeEngine();
            engine.Messages.Add(new TiaCompilerMessage("Warning", "", "The S7-1500 CPU display does not contain any password protection."));

            var result = await Compiler(engine).CompileAsync(Input());

            Assert.True(result.Success);
            Assert.Empty(result.Errors);
            Assert.Equal(PlcErrorKind.Protection, Assert.Single(result.Warnings).Kind);
            Assert.True(result.ElapsedS >= 0);
            Assert.Equal(_project, engine.Compiled);
            Assert.Equal(new[] { SessionStates.Compiling, "end" }, _states);
        }

        [Fact]
        public async Task Scenario2_TheErrorsOfTheCompilerComeBackStructured()
        {
            var engine = new FakeEngine();
            engine.Messages.Add(new TiaCompilerMessage("Error", "", "Password for confidential PLC configuration data is not configured in the PLC."));
            engine.Messages.Add(new TiaCompilerMessage("Error", "Users and roles", "A message nobody has seen before."));

            var result = await Compiler(engine).CompileAsync(Input());

            Assert.False(result.Success);
            Assert.Equal(2, result.Errors.Count);
            Assert.Equal(PlcErrorKind.Protection, result.Errors[0].Kind);
            Assert.Equal("tia", result.Errors[0].Platform);
            Assert.Equal(PlcErrorKind.Other, result.Errors[1].Kind);
            Assert.Equal("A message nobody has seen before.", result.Errors[1].OriginalMessage);
            Assert.Equal("Users and roles", result.Errors[1].Location.Block);
        }

        [Fact]
        public async Task TheSummaryLineOfTheCompilerIsNotAnErrorOrAWarning()
        {
            // Measured on TIA Portal V20: the tree ends in a summary leaf with the state of the run.
            var engine = new FakeEngine();
            engine.Messages.Add(new TiaCompilerMessage("Error", "", "Password for confidential PLC configuration data is not configured in the PLC."));
            engine.Messages.Add(new TiaCompilerMessage("Error", "", "Compiling finished (errors: 1; warnings: 1)"));
            engine.Messages.Add(new TiaCompilerMessage("Warning", "", "Compiling finished (errors: 0; warnings: 1)"));

            var result = await Compiler(engine).CompileAsync(Input());

            Assert.Single(result.Errors);
            Assert.Empty(result.Warnings);
        }

        [Fact]
        public async Task AProjectThatDoesNotExistIsAnErrorAndNothingIsCompiled()
        {
            var engine = new FakeEngine();

            var result = await Compiler(engine).CompileAsync(new CompileProjectInput { ProjectPath = _project + ".missing" });

            Assert.False(result.Success);
            Assert.Contains("No existe", Assert.Single(result.Errors).Message);
            Assert.Null(engine.Compiled);
            Assert.Empty(_states);
        }

        [Fact]
        public async Task WhenTheSessionDoesNotOpenTheResultSaysSo()
        {
            var result = await Compiler(new FakeEngine(), connects: false).CompileAsync(Input());

            Assert.False(result.Success);
            Assert.Contains("TIA Portal", Assert.Single(result.Errors).Message);
        }

        [Fact]
        public async Task AFailureOfTheCompilerCallIsAnErrorWithItsOriginalText()
        {
            var engine = new FakeEngine { Failure = new InvalidOperationException("The project is locked.") };

            var result = await Compiler(engine).CompileAsync(Input());

            Assert.False(result.Success);
            Assert.Contains("The project is locked.", Assert.Single(result.Errors).OriginalMessage);
            Assert.Equal("end", _states.Last());
        }

        [Fact]
        public async Task TheLogNamesThePlatformAndTheToolWithTheElapsedTime()
        {
            await Compiler(new FakeEngine()).CompileAsync(Input());

            Assert.Contains(_log, line => line.StartsWith("[tia] compile_project:", StringComparison.Ordinal) && line.Contains(" s"));
        }
    }
}

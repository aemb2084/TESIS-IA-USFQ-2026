using System.Diagnostics;
using System.Globalization;
using PlcMcp.Common;
using PlcMcp.Common.Contract;
using PlcMcp.Common.Errors;
using PlcMcp.Common.Projects;
using PlcMcp.Common.Session;

namespace PlcMcp.Logix;

/// <summary>Outcome of one build of the Logix Designer SDK.</summary>
public sealed class LogixBuildOutput
{
    private LogixBuildOutput(bool ok, string originalMessage)
    {
        Ok = ok;
        OriginalMessage = originalMessage;
    }

    public static LogixBuildOutput Success { get; } = new(true, "");

    public bool Ok { get; }

    /// <summary>The single error the build reported, in the manufacturer's words.</summary>
    public string OriginalMessage { get; }

    public static LogixBuildOutput Failed(string originalMessage) => new(false, originalMessage);
}

/// <summary>The compiler of Studio 5000, as <c>compile_project</c> needs it.</summary>
public interface ILogixBuildEngine
{
    /// <summary>Opens the project unless it is already the open one.</summary>
    Task EnsureOpenAsync(string acdPath);

    Task<LogixBuildOutput> BuildAsync();
}

/// <summary>
/// <c>compile_project</c> of mcp-logix. Studio 5000 reports a single error per build and no
/// location, so a project with several problems needs one build per problem; the correction
/// loop of the agent has to expect more iterations on this platform.
/// </summary>
public sealed class LogixProjectCompiler
{
    private const string Tool = "compile_project";

    private readonly ILogixBuildEngine _engine;
    private readonly Func<Func<Task>, Task<SessionOpenResult>> _openSession;
    private readonly Func<string, IDisposable> _begin;
    private readonly Action<string> _log;

    /// <param name="begin">Shows a session state (compiling) until the returned object is disposed.</param>
    public LogixProjectCompiler(
        ILogixBuildEngine engine,
        Func<Func<Task>, Task<SessionOpenResult>> openSession,
        Func<string, IDisposable> begin,
        Action<string> log)
    {
        _engine = engine;
        _openSession = openSession;
        _begin = begin;
        _log = log;
    }

    public async Task<CompileProjectResult> CompileAsync(CompileProjectInput input)
    {
        var result = new CompileProjectResult();
        if (!File.Exists(input.ProjectPath))
        {
            result.Errors.Add(ProjectErrors.Other(Platforms.Logix, Messages.ProjectNotFound(input.ProjectPath)));
            return result;
        }
        var session = await _openSession(() => _engine.EnsureOpenAsync(input.ProjectPath)).ConfigureAwait(false);
        if (!session.Connected)
        {
            result.Errors.Add(ProjectOpenFailures.Error(Platforms.Logix, session.LastFailure, session.Message));
            return result;
        }

        var watch = Stopwatch.StartNew();
        using (_begin(SessionStates.Compiling))
        {
            var build = await _engine.BuildAsync().ConfigureAwait(false);
            if (build.Ok)
            {
                result.Success = true;
            }
            else
            {
                result.Errors.Add(LogixMessageTranslator.Translate(build.OriginalMessage));
            }
        }
        result.ElapsedS = Math.Round(watch.Elapsed.TotalSeconds, 2);
        _log(string.Create(
            CultureInfo.InvariantCulture,
            $"[{Platforms.Logix}] {Tool}: {(result.Success ? "compiled" : "not compiled")} in {result.ElapsedS:0.00} s, {result.Errors.Count} errors"));
        return result;
    }
}

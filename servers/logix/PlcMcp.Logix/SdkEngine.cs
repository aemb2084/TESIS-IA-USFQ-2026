using System.Text;
using System.Text.RegularExpressions;
using PlcMcp.Common.Session;
using RockwellAutomation.LogixDesigner;
using RockwellAutomation.LogixDesigner.Logging;

namespace PlcMcp.Logix;

/// <summary>Keeps the events the SDK reports during one operation, to quote the manufacturer's text.</summary>
internal sealed class Recorder : IOperationEvent
{
    private readonly List<string> _lines = [];

    public IReadOnlyList<string> Lines
    {
        get
        {
            lock (_lines)
            {
                return _lines.ToList();
            }
        }
    }

    public void Error(string operation, string message) => Add("error", operation, message);

    public void Status(string operation, string message) => Add("status", operation, message);

    public void Progress(string operation, int percent)
    {
    }

    public void LogError(bool enabled)
    {
    }

    public void LogStatus(bool enabled)
    {
    }

    public void LogProgress(bool enabled)
    {
    }

    private void Add(string kind, string operation, string message)
    {
        lock (_lines)
        {
            _lines.Add($"[{kind}] {operation}: {message}");
        }
    }
}

/// <summary>
/// Runs the action that creates and opens a project as the launch of the session. The Logix
/// Designer SDK does not expose the processes it starts, so no PID is registered and the
/// supervisor never closes one.
/// </summary>
internal sealed class ProjectLauncher : ISessionLauncher
{
    public Func<Task>? Open { get; set; }

    public async Task<IReadOnlyCollection<int>> LaunchAsync(CancellationToken cancellation)
    {
        var open = Open ?? throw new InvalidOperationException("No project to open.");
        await open().ConfigureAwait(false);
        return [];
    }
}

/// <summary>The real <see cref="ILogixEngine"/>: Studio 5000 V38 through the Logix Designer SDK.</summary>
internal sealed partial class SdkEngine : ILogixEngine, ILogixBuildEngine, ILogixBlockEngine, IAsyncDisposable
{
    private readonly string _scratch = Path.Combine(Path.GetTempPath(), "mcp-logix-" + Guid.NewGuid().ToString("N"));
    private LogixProject? _project;
    private int _files;

    /// <summary>Path of the project that is open, or null.</summary>
    public string? OpenProjectPath { get; private set; }

    public async Task CreateAsync(string acdPath, string processor, int majorRevision, string name)
    {
        await CloseAsync().ConfigureAwait(false);
        // CreateNewProjectAsync leaves the project open in a session of its own; it is closed
        // and opened again so that every later call uses one known session.
        using (await LogixProject.CreateNewProjectAsync(acdPath, (uint)majorRevision, processor, name, new Recorder()).ConfigureAwait(false))
        {
        }
        await OpenAsync(acdPath).ConfigureAwait(false);
    }

    public async Task OpenAsync(string acdPath)
    {
        await CloseAsync().ConfigureAwait(false);
        _project = await LogixProject.OpenLogixProjectAsync(acdPath, new Recorder()).ConfigureAwait(false);
        OpenProjectPath = acdPath;
    }

    public Task<string> ExportAsync() => ExportAsync("Controller/Modules/Module[@Name='Local']");

    public async Task<string> ExportAsync(string xPath)
    {
        var file = NextFile("export");
        await Project.PartialExportToXmlFileAsync(xPath, file).ConfigureAwait(false);
        return await File.ReadAllTextAsync(file).ConfigureAwait(false);
    }

    public async Task<LogixImportResult> ImportRungsAsync(string routineXPath, uint position, uint replace, string l5x)
    {
        var file = NextFile("rungs");
        await File.WriteAllTextAsync(file, l5x, new UTF8Encoding(false)).ConfigureAwait(false);
        var recorder = new Recorder();
        Project.AddEventHandler(recorder);
        try
        {
            await Project.PartialImportRungsFromXmlFileAsync(
                routineXPath, position, replace, file, LogixProject.PartialImportOption.LeaveEdits).ConfigureAwait(false);
            return LogixImportResult.Success;
        }
        catch (Exception error) when (error is not OutOfMemoryException)
        {
            return LogixImportResult.Failed(Describe(error, recorder));
        }
        finally
        {
            Project.RemoveEventHandler(recorder);
        }
    }

    public async Task<LogixImportResult> ImportAsync(string xPath, string l5x)
    {
        var file = NextFile("import");
        await File.WriteAllTextAsync(file, l5x, new UTF8Encoding(false)).ConfigureAwait(false);
        var recorder = new Recorder();
        Project.AddEventHandler(recorder);
        try
        {
            await Project.PartialImportFromXmlFileAsync(
                xPath, file, LogixProject.ImportCollisionOptions.OverwriteOnColl, false).ConfigureAwait(false);
            return LogixImportResult.Success;
        }
        catch (Exception error) when (error is not OutOfMemoryException)
        {
            return LogixImportResult.Failed(Describe(error, recorder));
        }
        finally
        {
            Project.RemoveEventHandler(recorder);
        }
    }

    public Task SaveAsync() => Project.SaveAsync();

    /// <summary>
    /// Saves the open project and closes it, which frees the file for Studio 5000; the next
    /// call opens it again.
    /// </summary>
    public async Task SaveAndCloseAsync()
    {
        await Project.SaveAsync().ConfigureAwait(false);
        await CloseAsync().ConfigureAwait(false);
    }

    public Task EnsureOpenAsync(string acdPath) =>
        string.Equals(OpenProjectPath, acdPath, StringComparison.OrdinalIgnoreCase)
            ? Task.CompletedTask
            : OpenAsync(acdPath);

    public async Task<LogixBuildOutput> BuildAsync()
    {
        var recorder = new Recorder();
        Project.AddEventHandler(recorder);
        try
        {
            await Project.BuildAsync(LogixProject.RequestedBuildTarget.DefaultTarget).ConfigureAwait(false);
            return LogixBuildOutput.Success;
        }
        catch (Exception error) when (error is not OutOfMemoryException)
        {
            return LogixBuildOutput.Failed(Describe(error, recorder));
        }
        finally
        {
            Project.RemoveEventHandler(recorder);
        }
    }

    public async ValueTask DisposeAsync()
    {
        await CloseAsync().ConfigureAwait(false);
        try
        {
            if (Directory.Exists(_scratch))
            {
                Directory.Delete(_scratch, true);
            }
        }
        catch (IOException)
        {
            // Scratch files of this process only; leaving them behind is harmless.
        }
    }

    internal LogixProject Project => _project ?? throw new InvalidOperationException("No project is open.");

    /// <summary>
    /// The manufacturer's text of a failed operation: the exception message plus the lines of
    /// the import log that carry an error mnemonic, without local paths.
    /// </summary>
    internal static string Describe(Exception error, Recorder recorder)
    {
        var parts = new List<string> { Clean(error.Message) };
        foreach (var line in recorder.Lines)
        {
            foreach (Match match in MnemonicPattern().Matches(line))
            {
                var text = Clean($"{match.Groups[1].Value} - {match.Groups[2].Value}");
                if (!parts.Any(part => part.Contains(match.Groups[1].Value, StringComparison.Ordinal)))
                {
                    parts.Add(text);
                }
            }
        }
        var joined = string.Join(" | ", parts);
        return joined.Length > 800 ? joined[..800] : joined;
    }

    private static string Clean(string text) =>
        Regex.Replace(PathPattern().Replace(text, "<file>"), @"\s+", " ").Trim();

    private Task CloseAsync()
    {
        _project?.Dispose();
        _project = null;
        OpenProjectPath = null;
        return Task.CompletedTask;
    }

    private string NextFile(string purpose)
    {
        Directory.CreateDirectory(_scratch);
        return Path.Combine(_scratch, $"{purpose}-{Interlocked.Increment(ref _files):000}.L5X");
    }

    [GeneratedRegex(@"Mnemonic='([A-Za-z0-9_]+)'[^>]*>\s*([^<]*)", RegexOptions.Singleline)]
    private static partial Regex MnemonicPattern();

    [GeneratedRegex(@"[A-Za-z]:\\[^:*?""<>|\r\n]*\.(?:L5X|ACD)", RegexOptions.IgnoreCase)]
    private static partial Regex PathPattern();
}

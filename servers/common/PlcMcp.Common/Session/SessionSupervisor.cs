using System.Diagnostics;
using System.Globalization;

namespace PlcMcp.Common.Session;

/// <summary>
/// Supervises the session with the engineering software of one platform: opens it with a time
/// limit and retries, keeps the PIDs of the processes it launched, and closes only those.
/// A process the user opened is never closed: when it blocks the session, the
/// supervisor ends in <see cref="SessionStates.Error"/> and asks the engineer to act.
/// </summary>
public sealed class SessionSupervisor
{
    private readonly object _gate = new();
    private readonly ISessionLauncher _launcher;
    private readonly IProcessTerminator _terminator;
    private readonly Action<string> _log;
    private readonly HashSet<int> _owned = new();
    private readonly Stopwatch _sinceChange = Stopwatch.StartNew();
    private string _state = SessionStates.Disconnected;

    public SessionSupervisor(
        string platform,
        ISessionLauncher launcher,
        IProcessTerminator terminator,
        SessionOptions options,
        Action<string>? log = null)
    {
        Platform = platform;
        _launcher = launcher;
        _terminator = terminator;
        Options = options;
        _log = log ?? (_ => { });
    }

    /// <summary>Raised on every state change, with the new status.</summary>
    public event Action<SessionStatus>? StateChanged;

    public string Platform { get; }

    public SessionOptions Options { get; }

    public string State
    {
        get
        {
            lock (_gate)
            {
                return _state;
            }
        }
    }

    /// <summary>PIDs of the processes this supervisor launched and has not closed.</summary>
    public IReadOnlyCollection<int> OwnedPids
    {
        get
        {
            lock (_gate)
            {
                return _owned.ToArray();
            }
        }
    }

    public SessionStatus Status()
    {
        lock (_gate)
        {
            return new SessionStatus
            {
                Platform = Platform,
                State = _state,
                ElapsedS = Math.Round(_sinceChange.Elapsed.TotalSeconds, 1),
            };
        }
    }

    /// <summary>Opens the session: one attempt plus <see cref="SessionOptions.Retries"/> retries.</summary>
    public async Task<SessionOpenResult> OpenAsync()
    {
        SetState(SessionStates.Connecting);
        var attempts = Options.Retries + 1;
        var lastFailure = "";
        for (var attempt = 1; attempt <= attempts; attempt++)
        {
            var failure = await TryLaunchAsync().ConfigureAwait(false);
            lastFailure = failure ?? "";
            if (failure == null)
            {
                SetState(SessionStates.Connected);
                Log($"session: connected on attempt {attempt}/{attempts}");
                return new SessionOpenResult(true, attempt, "");
            }
            Log(attempt < attempts
                ? $"session: attempt {attempt}/{attempts} failed ({failure}); retry {attempt} of {Options.Retries}"
                : $"session: attempt {attempt}/{attempts} failed ({failure}); no retries left");
        }
        SetState(SessionStates.Error);
        return new SessionOpenResult(false, attempts, Messages.SessionNotOpened(Platform, attempts, Options.Timeout), lastFailure);
    }

    /// <summary>
    /// Closes a process only when this supervisor launched it. A foreign PID is refused and
    /// nothing is closed.
    /// </summary>
    public bool TryClose(int pid)
    {
        lock (_gate)
        {
            if (!_owned.Remove(pid))
            {
                Log($"session: close of PID {pid} refused, the supervisor did not launch it");
                return false;
            }
        }
        _terminator.Terminate(pid);
        Log($"session: closed own PID {pid}");
        return true;
    }

    /// <summary>Closes every process this supervisor launched and leaves the session disconnected.</summary>
    public void CloseOwned()
    {
        foreach (var pid in OwnedPids)
        {
            TryClose(pid);
        }
        SetState(SessionStates.Disconnected);
    }

    /// <summary>
    /// Shows an activity state (compiling, simulating) until the returned object is disposed,
    /// then goes back to connected.
    /// </summary>
    public IDisposable Begin(string activityState)
    {
        SetState(activityState);
        return new Activity(this);
    }

    /// <summary>Marks the session as failed, for errors found after it was opened.</summary>
    public void Fail() => SetState(SessionStates.Error);

    private async Task<string?> TryLaunchAsync()
    {
        using var cancellation = new CancellationTokenSource();
        Task<IReadOnlyCollection<int>> launch;
        try
        {
            launch = _launcher.LaunchAsync(cancellation.Token);
        }
        catch (Exception error)
        {
            return Describe(error);
        }
        var finished = await Task.WhenAny(launch, Task.Delay(Options.Timeout)).ConfigureAwait(false);
        if (finished != launch)
        {
            cancellation.Cancel();
            // If the abandoned attempt still opens something later, that process is ours:
            // nobody is using it, so it is closed as soon as it shows up.
            _ = launch.ContinueWith(CloseLateProcesses, TaskScheduler.Default);
            return "no answer in " + Options.Timeout.TotalSeconds.ToString("0.#", CultureInfo.InvariantCulture) + " s";
        }
        try
        {
            var pids = await launch.ConfigureAwait(false);
            lock (_gate)
            {
                foreach (var pid in pids)
                {
                    _owned.Add(pid);
                }
            }
            return null;
        }
        catch (Exception error)
        {
            return Describe(error);
        }
    }

    private void CloseLateProcesses(Task<IReadOnlyCollection<int>> late)
    {
        if (late.Status != TaskStatus.RanToCompletion)
        {
            _ = late.Exception; // observed: the attempt was already reported as failed
            return;
        }
        foreach (var pid in late.Result)
        {
            _terminator.Terminate(pid);
            Log($"session: closed own PID {pid} of an attempt that had timed out");
        }
    }

    private void SetState(string state)
    {
        SessionStatus status;
        lock (_gate)
        {
            _state = state;
            _sinceChange.Restart();
            status = new SessionStatus { Platform = Platform, State = state, ElapsedS = 0 };
        }
        StateChanged?.Invoke(status);
    }

    private void Log(string line) => _log($"[{Platform}] {line}");

    private static string Describe(Exception error)
    {
        var inner = error is AggregateException aggregate ? aggregate.GetBaseException() : error;
        return inner.GetType().Name + ": " + inner.Message.Replace("\r", " ").Replace("\n", " ").Trim();
    }

    private sealed class Activity : IDisposable
    {
        private readonly SessionSupervisor _owner;
        private bool _done;

        public Activity(SessionSupervisor owner) => _owner = owner;

        public void Dispose()
        {
            if (_done)
            {
                return;
            }
            _done = true;
            if (_owner.State != SessionStates.Error)
            {
                _owner.SetState(SessionStates.Connected);
            }
        }
    }
}

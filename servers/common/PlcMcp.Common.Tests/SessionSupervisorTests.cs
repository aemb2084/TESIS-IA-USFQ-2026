using System.Diagnostics;
using System.Text.Json;
using PlcMcp.Common.Session;

namespace PlcMcp.Common.Tests;

/// <summary>
/// TESIS-TASK-C1-SESION: the platform session supervisor with simulated processes.
/// </summary>
public class SessionSupervisorTests
{
    private static readonly TimeSpan Short = TimeSpan.FromMilliseconds(80);

    /// <summary>A launcher whose attempts are scripted: answer with PIDs, hang, or throw.</summary>
    private sealed class FakeLauncher : ISessionLauncher
    {
        private readonly Queue<Func<CancellationToken, Task<IReadOnlyCollection<int>>>> _script = new();

        public int Calls { get; private set; }

        public FakeLauncher Answers(params int[] pids)
        {
            _script.Enqueue(_ => Task.FromResult<IReadOnlyCollection<int>>(pids));
            return this;
        }

        public FakeLauncher Hangs()
        {
            _script.Enqueue(async token =>
            {
                await Task.Delay(Timeout.Infinite, token);
                return Array.Empty<int>();
            });
            return this;
        }

        public FakeLauncher AnswersLate(TimeSpan after, params int[] pids)
        {
            _script.Enqueue(async _ =>
            {
                await Task.Delay(after);
                return pids;
            });
            return this;
        }

        public FakeLauncher Throws(string message)
        {
            _script.Enqueue(_ => throw new InvalidOperationException(message));
            return this;
        }

        public Task<IReadOnlyCollection<int>> LaunchAsync(CancellationToken cancellation)
        {
            Calls++;
            return _script.Count > 0 ? _script.Dequeue()(cancellation) : Hang(cancellation);
        }

        private static async Task<IReadOnlyCollection<int>> Hang(CancellationToken token)
        {
            await Task.Delay(Timeout.Infinite, token);
            return Array.Empty<int>();
        }
    }

    private sealed class FakeTerminator : IProcessTerminator
    {
        public List<int> Terminated { get; } = new();

        public void Terminate(int pid) => Terminated.Add(pid);
    }

    private static SessionSupervisor Supervisor(
        ISessionLauncher launcher,
        FakeTerminator terminator,
        List<string> log,
        int retries = 2,
        string platform = Platforms.Tia) =>
        new(platform, launcher, terminator, new SessionOptions(Short, retries), log.Add);

    [Fact]
    public void ANewSupervisorIsDisconnected()
    {
        var supervisor = Supervisor(new FakeLauncher(), new FakeTerminator(), new List<string>());
        Assert.Equal(SessionStates.Disconnected, supervisor.State);
        Assert.Empty(supervisor.OwnedPids);
    }

    [Fact]
    public async Task OpeningGoesThroughConnectingToConnectedAndRegistersThePids()
    {
        var states = new List<string>();
        var supervisor = Supervisor(new FakeLauncher().Answers(101, 102), new FakeTerminator(), new List<string>());
        supervisor.StateChanged += status => states.Add(status.State);

        var result = await supervisor.OpenAsync();

        Assert.True(result.Connected);
        Assert.Equal(1, result.Attempts);
        Assert.Equal(new[] { SessionStates.Connecting, SessionStates.Connected }, states);
        Assert.Equal(new[] { 101, 102 }, supervisor.OwnedPids.OrderBy(p => p));
    }

    [Fact]
    public async Task Scenario1_GivenNoAnswerOnTheFirstAttempt_WhenOpenedWithTwoRetries_ThenConnectedAndTheRetryIsLogged()
    {
        var log = new List<string>();
        var launcher = new FakeLauncher().Hangs().Answers(200);
        var supervisor = Supervisor(launcher, new FakeTerminator(), log, retries: 2);

        var result = await supervisor.OpenAsync();

        Assert.True(result.Connected);
        Assert.Equal(SessionStates.Connected, supervisor.State);
        Assert.Equal(2, result.Attempts);
        Assert.Equal(2, launcher.Calls);
        Assert.Contains(log, line => line.Contains("[tia]") && line.Contains("retry"));
    }

    [Fact]
    public async Task Scenario2_GivenAForeignProcessBlocksTheSession_WhenRetriesRunOut_ThenErrorAndNothingIsClosed()
    {
        var terminator = new FakeTerminator();
        var launcher = new FakeLauncher(); // always hangs: something the supervisor did not launch blocks it
        var supervisor = Supervisor(launcher, terminator, new List<string>(), retries: 2);

        var result = await supervisor.OpenAsync();

        Assert.False(result.Connected);
        Assert.Equal(SessionStates.Error, supervisor.State);
        Assert.Equal(3, launcher.Calls);
        Assert.Empty(terminator.Terminated);
        Assert.Contains("TIA Portal", result.Message);
        Assert.Contains("cierre", result.Message, StringComparison.OrdinalIgnoreCase);
    }

    [Fact]
    public void TheMessageOfTiaPortalNamesTheOpennessAccessDialog()
    {
        // Measured on 2026-11-17: a rebuilt PlcMcp.Tia.exe is not on the Openness allow list any
        // more, TIA Portal waits for the engineer's answer and the session never opens.
        var tia = Messages.SessionNotOpened(Platforms.Tia, 3, TimeSpan.FromSeconds(180));
        Assert.Contains("Openness", tia);
        Assert.Contains("Sí a todos", tia);
        Assert.DoesNotContain("Openness", Messages.SessionNotOpened(Platforms.Logix, 3, TimeSpan.FromSeconds(180)));
    }

    [Fact]
    public async Task TheResultKeepsWhatTheLastFailedAttemptReported()
    {
        var launcher = new FakeLauncher().Throws("first").Throws("FtspAdapter.exe not found");
        var supervisor = Supervisor(launcher, new FakeTerminator(), new List<string>(), retries: 1);

        var result = await supervisor.OpenAsync();

        Assert.False(result.Connected);
        Assert.Contains("FtspAdapter.exe not found", result.LastFailure);
    }

    [Fact]
    public async Task AnExceptionOfTheLauncherCountsAsAFailedAttempt()
    {
        var log = new List<string>();
        var launcher = new FakeLauncher().Throws("EngineeringSecurityException").Answers(7);
        var supervisor = Supervisor(launcher, new FakeTerminator(), log);

        var result = await supervisor.OpenAsync();

        Assert.True(result.Connected);
        Assert.Contains(log, line => line.Contains("EngineeringSecurityException"));
    }

    [Fact]
    public async Task ClosingAPidTheSupervisorDidNotLaunchIsRefused()
    {
        var terminator = new FakeTerminator();
        var log = new List<string>();
        var supervisor = Supervisor(new FakeLauncher().Answers(101), terminator, log);
        await supervisor.OpenAsync();

        Assert.False(supervisor.TryClose(999));
        Assert.Empty(terminator.Terminated);
        Assert.Contains(log, line => line.Contains("999") && line.Contains("refused"));

        Assert.True(supervisor.TryClose(101));
        Assert.Equal(new[] { 101 }, terminator.Terminated);
        Assert.Empty(supervisor.OwnedPids);
    }

    [Fact]
    public async Task CloseOwnedTerminatesOnlyRegisteredPidsAndDisconnects()
    {
        var terminator = new FakeTerminator();
        var supervisor = Supervisor(new FakeLauncher().Answers(101, 102), terminator, new List<string>());
        await supervisor.OpenAsync();

        supervisor.CloseOwned();

        Assert.Equal(new[] { 101, 102 }, terminator.Terminated.OrderBy(p => p));
        Assert.Equal(SessionStates.Disconnected, supervisor.State);
    }

    [Fact]
    public async Task AProcessOfAnAttemptThatTimedOutIsTheSupervisorsAndIsClosedWhenItShowsUp()
    {
        var terminator = new FakeTerminator();
        var launcher = new FakeLauncher().AnswersLate(TimeSpan.FromMilliseconds(250), 55).Answers(56);
        var supervisor = Supervisor(launcher, terminator, new List<string>());

        var result = await supervisor.OpenAsync();
        Assert.True(result.Connected);
        await Task.Delay(500);

        Assert.Equal(new[] { 55 }, terminator.Terminated);
        Assert.Equal(new[] { 56 }, supervisor.OwnedPids);
    }

    [Fact]
    public async Task AnActivityShowsItsStateAndGoesBackToConnected()
    {
        var supervisor = Supervisor(new FakeLauncher().Answers(1), new FakeTerminator(), new List<string>());
        await supervisor.OpenAsync();

        using (supervisor.Begin(SessionStates.Compiling))
        {
            Assert.Equal(SessionStates.Compiling, supervisor.State);
        }
        Assert.Equal(SessionStates.Connected, supervisor.State);
    }

    [Fact]
    public async Task TheStatusSerializesWithTheContractFieldNames()
    {
        var supervisor = Supervisor(new FakeLauncher().Answers(1), new FakeTerminator(), new List<string>(), platform: Platforms.Logix);
        await supervisor.OpenAsync();

        using var document = JsonDocument.Parse(Contract.ContractJson.Serialize(supervisor.Status()));
        var root = document.RootElement;
        Assert.Equal("logix", root.GetProperty("platform").GetString());
        Assert.Equal("connected", root.GetProperty("state").GetString());
        Assert.True(root.GetProperty("elapsed_s").GetDouble() >= 0);
    }

    [Theory]
    [InlineData(SessionStates.Disconnected, "[desconectado]")]
    [InlineData(SessionStates.Connecting, "[conectando…]")]
    [InlineData(SessionStates.Connected, "[conectado]")]
    [InlineData(SessionStates.Compiling, "[compilando…]")]
    [InlineData(SessionStates.Simulating, "[simulando…]")]
    [InlineData(SessionStates.Error, "[error]")]
    public void EveryStateHasTheConsoleLabelOfTheStyleGuide(string state, string label) =>
        Assert.Equal(label, SessionStates.Label(state));

    [Fact]
    public void OptionsComeFromTheEnvironmentWithDefaults()
    {
        var defaults = SessionOptions.FromEnvironment(_ => null);
        Assert.Equal(TimeSpan.FromSeconds(180), defaults.Timeout);
        Assert.Equal(2, defaults.Retries);

        var custom = SessionOptions.FromEnvironment(name => name == "PLC_SESSION_TIMEOUT_S" ? "30" : "0");
        Assert.Equal(TimeSpan.FromSeconds(30), custom.Timeout);
        Assert.Equal(0, custom.Retries);
    }

    [Fact]
    public async Task TheRealTerminatorClosesAProcessTheSupervisorLaunched()
    {
        // A process of this test, never one of the user: ping waits about a minute.
        using var own = Process.Start(new ProcessStartInfo("ping", "-n 60 127.0.0.1")
        {
            CreateNoWindow = true,
            UseShellExecute = false,
            RedirectStandardOutput = true,
        })!;
        var supervisor = new SessionSupervisor(
            Platforms.Logix,
            new FakeLauncher().Answers(own.Id),
            new ProcessTerminator(),
            new SessionOptions(TimeSpan.FromSeconds(5), 0),
            _ => { });
        await supervisor.OpenAsync();

        supervisor.CloseOwned();

        Assert.True(own.WaitForExit(10000));
    }
}

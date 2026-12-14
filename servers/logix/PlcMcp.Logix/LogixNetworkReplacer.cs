using System.Xml.Linq;
using PlcMcp.Common;
using PlcMcp.Common.Contract;
using PlcMcp.Common.Ladder;
using PlcMcp.Common.Projects;
using PlcMcp.Common.Session;

namespace PlcMcp.Logix;

/// <summary>
/// <c>replace_network</c> of mcp-logix: one rung of an AOI or of a routine is replaced by a
/// network of the neutral Ladder, with the SDK's own operation for rungs. The other rungs are
/// not part of what is sent (measured in TESIS-TASK-C4-FACTIBILIDAD). It does not build the
/// project.
/// </summary>
public sealed class LogixNetworkReplacer
{
    /// <summary>What the language model reads about the tool.</summary>
    public const string Description =
        "replace_network: replace one rung of an AOI or of a routine of a Studio 5000 V38 project "
        + "with a network of the neutral Ladder; index is the one export_block gives (from 0). Every "
        + "other rung stays as it is, also those outside the neutral Ladder. In an AOI the rung may "
        + "only use variables the AOI already declares, and the preset of a timer or counter cannot "
        + "change (it is the value of its tag: use import_block for the whole block); in a routine "
        + "only contacts and coils over tags. Returns replaced, index and errors. Run compile_project "
        + "after. Do not use it to add or remove rungs or to change the interface.";

    private const string Platform = Platforms.Logix;
    private const string AoisPath = "Controller/AddOnInstructionDefinitions";
    private const string ProgramsPath = "Controller/Programs";

    private readonly ILogixBlockEngine _engine;
    private readonly Func<Func<Task>, Task<SessionOpenResult>> _openSession;
    private readonly Action<string> _log;

    public LogixNetworkReplacer(ILogixBlockEngine engine, Func<Func<Task>, Task<SessionOpenResult>> openSession, Action<string> log)
    {
        _engine = engine;
        _openSession = openSession;
        _log = log;
    }

    public async Task<ReplaceNetworkResult> ReplaceAsync(ReplaceNetworkInput input)
    {
        var result = new ReplaceNetworkResult { Index = input.Index };
        var wrong = BlockToolInputs.Check(Platform, input.Platform, input.ProjectPath);
        if (wrong != null)
        {
            result.Errors.Add(wrong);
            return result;
        }
        var name = input.BlockName;
        try
        {
            var session = await _openSession(() => _engine.EnsureOpenAsync(input.ProjectPath)).ConfigureAwait(false);
            if (!session.Connected)
            {
                result.Errors.Add(ProjectOpenFailures.Error(Platform, session.LastFailure, session.Message));
                return result;
            }
            var aois = (await Collection(AoisPath).ConfigureAwait(false)).Elements("AddOnInstructionDefinition").ToList();
            var programs = (await Collection(ProgramsPath).ConfigureAwait(false)).Elements("Program").ToList();
            var aoi = input.Program == null ? aois.FirstOrDefault(candidate => Same(Name(candidate), input.BlockName)) : null;

            LadderReadResult read;
            string path;
            Func<string, string, string> file;
            if (aoi != null)
            {
                name = Name(aoi);
                read = L5xLadderReader.ReadAoi(aoi);
                path = L5xCall.AoiRoutinePath(name);
                var aoiName = name;
                file = (text, comment) => L5xCall.AoiRungFile(aoiName, text, comment);
            }
            else
            {
                var routines = programs
                    .Where(program => input.Program == null || Same(Name(program), input.Program))
                    .SelectMany(program => program.Elements("Routines").Elements("Routine").Select(routine => (Program: Name(program), Routine: routine)))
                    .Where(candidate => Same(Name(candidate.Routine), input.BlockName))
                    .ToList();
                if (routines.Count == 0)
                {
                    var available = aois.Select(Name).Concat(programs.SelectMany(program => program.Elements("Routines").Elements("Routine").Select(Name))).Distinct();
                    result.Errors.Add(ProjectErrors.Other(Platform, Messages.BlockNotInProject(input.BlockName, available)));
                    return result;
                }
                if (routines.Count > 1)
                {
                    result.Errors.Add(ProjectErrors.Other(Platform, Messages.RoutineInSeveralPrograms(input.BlockName, routines.Select(candidate => candidate.Program))));
                    return result;
                }
                var (program, routine) = routines[0];
                name = Name(routine);
                read = L5xLadderReader.ReadRoutine(routine);
                path = L5xCall.RoutinePath(program, name);
                var routineName = name;
                file = (text, comment) => L5xCall.RungFile(program, routineName, text, comment);
            }

            var indices = read.Networks.Select(network => network.Index).ToList();
            if (!indices.Contains(input.Index))
            {
                result.Errors.Add(BlockToolInputs.BlockError(Platform, name, Messages.NetworkNotInBlock(name, input.Index, indices)));
                return result;
            }
            var text = Text(read, aoi != null, input, result.Errors);
            if (text == null)
            {
                return result;
            }
            // The position is the place of the rung in the routine, counted from 0.
            var replaced = await _engine.ImportRungsAsync(
                path, (uint)indices.IndexOf(input.Index), 1, file(text, input.Network.Title)).ConfigureAwait(false);
            if (!replaced.Ok)
            {
                result.Errors.Add(BlockToolInputs.BlockError(
                    Platform, name, Messages.NetworkNotReplaced(Platform, name, input.Index), replaced.OriginalMessage));
                return result;
            }
            await _engine.SaveAsync().ConfigureAwait(false);
            result.Replaced = true;
        }
        catch (Exception error) when (error is not OutOfMemoryException)
        {
            result.Errors.Add(BlockToolInputs.BlockError(
                Platform, name, Messages.NetworkNotReplaced(Platform, name, input.Index), BlockToolInputs.OneLine(error)));
        }
        _log($"[{Platform}] replace_network: {name} rung {input.Index} {(result.Replaced ? "replaced" : "not replaced")}, {result.Errors.Count} errors");
        return result;
    }

    /// <summary>The text of the new rung, or null with the errors that prevent it.</summary>
    private static string? Text(LadderReadResult read, bool aoi, ReplaceNetworkInput input, List<PlcError> errors)
    {
        LadderBlock? scope;
        if (!aoi)
        {
            scope = LadderNetworks.ForTags(input.Network, out var reason);
            if (scope == null)
            {
                errors.Add(NetworkError(read.Name, input.Index, reason!));
                return null;
            }
        }
        else if (read.NeutralInterface == null)
        {
            errors.Add(NetworkError(read.Name, input.Index, Messages.NetworkInterfaceOutside(read.Name)));
            return null;
        }
        else
        {
            scope = LadderNetworks.ForInterface(read.Name, read.NeutralInterface, input.Network);
            // Measured: the preset of a timer or a counter is the value of its tag, not part of
            // the rung. Replacing a rung cannot change it.
            foreach (var output in input.Network.Outputs.Where(output => output.Instance != null))
            {
                var current = read.Networks.Where(network => network.Network != null)
                    .SelectMany(network => network.Network!.Outputs)
                    .FirstOrDefault(candidate => Same(candidate.Instance ?? "", output.Instance!));
                if (current == null || current.PresetMs != output.PresetMs || current.Preset != output.Preset)
                {
                    errors.Add(NetworkError(read.Name, input.Index, Messages.NetworkPresetNeedsBlock(output.Instance!)));
                    return null;
                }
            }
        }
        var written = LadderWriting.Run(Platform, scope, () => L5xLadderWriter.RungText(input.Network, 1, new LadderSymbols(scope)));
        if (written.Errors.Count > 0 || written.Text == null)
        {
            errors.AddRange(LadderNetworks.Relocate(written.Errors, read.Name, input.Index));
            return null;
        }
        return written.Text;
    }

    private static PlcError NetworkError(string block, int index, string message)
    {
        var error = BlockToolInputs.BlockError(Platform, block, message);
        error.Location.Network = index;
        return error;
    }

    private async Task<XElement> Collection(string xPath)
    {
        var name = xPath[(xPath.LastIndexOf('/') + 1)..];
        var document = XDocument.Parse(await _engine.ExportAsync(xPath).ConfigureAwait(false));
        // An export also carries context and dependencies; the collection asked for is the target.
        return document.Descendants(name).FirstOrDefault(element => (string?)element.Attribute("Use") == "Target")
            ?? document.Descendants(name).FirstOrDefault()
            ?? new XElement(name);
    }

    private static string Name(XElement element) => (string?)element.Attribute("Name") ?? "";

    private static bool Same(string left, string right) => string.Equals(left, right, StringComparison.OrdinalIgnoreCase);
}

using System.Xml.Linq;
using PlcMcp.Common;
using PlcMcp.Common.Contract;
using PlcMcp.Common.Ladder;
using PlcMcp.Common.Projects;
using PlcMcp.Common.Session;

namespace PlcMcp.Logix;

/// <summary>
/// <c>export_block</c> of mcp-logix: the logic of an AOI or of a routine, rung by rung. The
/// project is exported partially by the SDK and read by code (<see cref="L5xLadderReader"/>). It
/// reads only: nothing is imported or saved. An AOI is looked up first; a routine can name its
/// program, and must when two programs have a routine of that name.
/// </summary>
public sealed class LogixBlockExporter
{
    private const string Platform = Platforms.Logix;
    private const string AoisPath = "Controller/AddOnInstructionDefinitions";
    private const string ProgramsPath = "Controller/Programs";

    private readonly ILogixBlockEngine _engine;
    private readonly Func<Func<Task>, Task<SessionOpenResult>> _openSession;
    private readonly Action<string> _log;

    public LogixBlockExporter(ILogixBlockEngine engine, Func<Func<Task>, Task<SessionOpenResult>> openSession, Action<string> log)
    {
        _engine = engine;
        _openSession = openSession;
        _log = log;
    }

    public async Task<ExportBlockResult> ExportAsync(ExportBlockInput input)
    {
        var result = new ExportBlockResult { Name = input.BlockName };
        var wrong = BlockToolInputs.Check(Platform, input.Platform, input.ProjectPath);
        if (wrong != null)
        {
            result.Errors.Add(wrong);
            return result;
        }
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
            if (aoi != null)
            {
                result.Kind = BlockKinds.Aoi;
                Fill(result, L5xLadderReader.ReadAoi(aoi));
            }
            else
            {
                Routine(result, input, aois, programs);
            }
        }
        catch (Exception error) when (error is not OutOfMemoryException)
        {
            result.Networks.Clear();
            result.Block = null;
            var original = BlockToolInputs.OneLine(error);
            result.Errors.Add(ProjectOpenFailures.IsOpenElsewhere(original)
                ? ProjectOpenFailures.Error(Platform, original, Messages.BlockNotExported(Platform, result.Name))
                : BlockToolInputs.BlockError(Platform, result.Name, Messages.BlockNotExported(Platform, result.Name), original));
        }
        _log($"[{Platform}] export_block: {result.Name}, {result.Networks.Count(network => network.Status == NetworkStatus.Converted)}/{result.Networks.Count} rungs converted, {result.Errors.Count} errors");
        return result;
    }

    private static void Routine(ExportBlockResult result, ExportBlockInput input, List<XElement> aois, List<XElement> programs)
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
            return;
        }
        if (routines.Count > 1)
        {
            result.Errors.Add(ProjectErrors.Other(Platform, Messages.RoutineInSeveralPrograms(input.BlockName, routines.Select(candidate => candidate.Program))));
            return;
        }
        result.Kind = BlockKinds.Routine;
        Fill(result, L5xLadderReader.ReadRoutine(routines[0].Routine));
    }

    private static void Fill(ExportBlockResult result, LadderReadResult read)
    {
        result.Name = read.Name;
        result.Language = read.Language;
        result.Interface = read.Interface;
        result.Block = read.Block;
        result.Networks.AddRange(read.Networks);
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

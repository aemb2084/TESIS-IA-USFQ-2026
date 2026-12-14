using System.Globalization;
using System.Security;
using System.Xml.Linq;
using PlcMcp.Common;
using PlcMcp.Common.Contract;
using PlcMcp.Common.Ladder;
using PlcMcp.Common.Projects;
using PlcMcp.Common.Session;

namespace PlcMcp.Logix;

/// <summary>
/// The partial-import files of a block call (C5): the program and task a project created by the
/// SDK lacks, the tag of the AOI type and the rung with the call. Measured in
/// TESIS-TASK-C5-FACTIBILIDAD.
/// </summary>
public static class L5xCall
{
    public const string MainProgram = "MainProgram";
    public const string MainRoutine = "MainRoutine";
    public const string MainTask = "MainTask";

    private const string Header = "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>";
    private const string ExportOptions =
        "NoRawData L5KData DecoratedData Dependencies ForceProtectedEncoding AllProjDocTrans";

    public static string RoutinePath(string program, string routine) =>
        $"Controller/Programs/Program[@Name='{program}']/Routines/Routine[@Name='{routine}']";

    /// <summary>A program with one Ladder routine. A routine cannot be imported empty, so it starts with NOP.</summary>
    public static string ProgramFile(string program, string routine) =>
        Wrap("Program", program,
            "<Programs Use=\"Context\">\n"
            + $"<Program Use=\"Target\" Name=\"{Escape(program)}\" TestEdits=\"false\" MainRoutineName=\"{Escape(routine)}\" Disabled=\"false\" UseAsFolder=\"false\">\n"
            + "<Tags/>\n<Routines>\n"
            + $"<Routine Name=\"{Escape(routine)}\" Type=\"RLL\">\n<RLLContent>\n"
            + "<Rung Number=\"0\" Type=\"N\">\n<Text><![CDATA[NOP();]]></Text>\n</Rung>\n"
            + "</RLLContent>\n</Routine>\n</Routines>\n</Program>\n</Programs>");

    /// <summary>A continuous task that runs one program.</summary>
    public static string TaskFile(string task, string program) =>
        Wrap("Task", task,
            "<Tasks Use=\"Context\">\n"
            + $"<Task Use=\"Target\" Name=\"{Escape(task)}\" Type=\"CONTINUOUS\" Priority=\"10\" Watchdog=\"500\" DisableUpdateOutputs=\"false\" InhibitTask=\"false\">\n"
            + $"<ScheduledPrograms>\n<ScheduledProgram Name=\"{Escape(program)}\"/>\n</ScheduledPrograms>\n</Task>\n</Tasks>");

    /// <summary>A controller tag of the type of an AOI: its instance.</summary>
    public static string InstanceTagFile(string tag, string aoi) =>
        Wrap("Tag", tag,
            "<Tags Use=\"Context\">\n"
            + $"<Tag Name=\"{Escape(tag)}\" TagType=\"Base\" DataType=\"{Escape(aoi)}\" Constant=\"false\" ExternalAccess=\"Read/Write\"/>\n</Tags>");

    /// <summary>One rung for <c>PartialImportRungsFromXmlFileAsync</c>.</summary>
    public static string RungFile(string program, string routine, string text, string comment = "") =>
        $"{Header}\n<RSLogix5000Content SchemaRevision=\"1.0\" SoftwareRevision=\"38.01\" TargetType=\"Rung\" TargetCount=\"1\""
        + $" ContainsContext=\"true\" ExportOptions=\"{ExportOptions}\">\n<Controller Use=\"Context\" Name=\"Contexto\">\n"
        + $"<Programs Use=\"Context\">\n<Program Use=\"Context\" Name=\"{Escape(program)}\">\n<Routines Use=\"Context\">\n"
        + $"<Routine Use=\"Context\" Name=\"{Escape(routine)}\">\n<RLLContent Use=\"Context\">\n"
        + "<Rung Use=\"Target\" Number=\"0\" Type=\"N\">\n"
        + (comment.Length > 0 ? $"<Comment><![CDATA[{comment}]]></Comment>\n" : "")
        + $"<Text><![CDATA[{text}]]></Text>\n</Rung>\n"
        + "</RLLContent>\n</Routine>\n</Routines>\n</Program>\n</Programs>\n</Controller>\n</RSLogix5000Content>\n";

    /// <summary>The routine with the logic of an AOI.</summary>
    public static string AoiRoutinePath(string aoi) =>
        $"Controller/AddOnInstructionDefinitions/AddOnInstructionDefinition[@Name='{aoi}']/Routines/Routine[@Name='{L5xLadderWriter.RoutineName}']";

    /// <summary>One rung of the logic of an AOI for <c>PartialImportRungsFromXmlFileAsync</c>.</summary>
    public static string AoiRungFile(string aoi, string text, string comment) =>
        $"{Header}\n<RSLogix5000Content SchemaRevision=\"1.0\" SoftwareRevision=\"38.01\" TargetType=\"Rung\" TargetCount=\"1\""
        + $" ContainsContext=\"true\" ExportOptions=\"{ExportOptions}\">\n<Controller Use=\"Context\" Name=\"Contexto\">\n"
        + $"<AddOnInstructionDefinitions Use=\"Context\">\n<AddOnInstructionDefinition Use=\"Context\" Name=\"{Escape(aoi)}\">\n"
        + $"<Routines Use=\"Context\">\n<Routine Use=\"Context\" Name=\"{L5xLadderWriter.RoutineName}\">\n<RLLContent Use=\"Context\">\n"
        + "<Rung Use=\"Target\" Number=\"0\" Type=\"N\">\n"
        + (comment.Length > 0 ? $"<Comment><![CDATA[{comment}]]></Comment>\n" : "")
        + $"<Text><![CDATA[{text}]]></Text>\n</Rung>\n"
        + "</RLLContent>\n</Routine>\n</Routines>\n</AddOnInstructionDefinition>\n</AddOnInstructionDefinitions>\n</Controller>\n</RSLogix5000Content>\n";

    private static string Wrap(string targetType, string targetName, string content) =>
        $"{Header}\n<RSLogix5000Content SchemaRevision=\"1.0\" SoftwareRevision=\"38.01\" TargetName=\"{Escape(targetName)}\""
        + $" TargetType=\"{targetType}\" ContainsContext=\"true\" ExportOptions=\"{ExportOptions}\">\n"
        + $"<Controller Use=\"Context\" Name=\"Contexto\">\n{content}\n</Controller>\n</RSLogix5000Content>\n";

    private static string Escape(string value) => SecurityElement.Escape(value) ?? "";
}

/// <summary>
/// <c>import_block</c>, <c>list_blocks</c> and <c>add_block_call</c> of mcp-logix. The block is
/// translated by code (<see cref="L5xLadderWriter"/>); what Studio 5000 rejects comes back in the
/// common error format with the manufacturer's text.
/// </summary>
public sealed class LogixBlockTools
{
    private const string Platform = Platforms.Logix;
    private const string AoisPath = "Controller/AddOnInstructionDefinitions";
    private const string ProgramsPath = "Controller/Programs";
    private const string TasksPath = "Controller/Tasks";
    private const string TagsPath = "Controller/Tags";

    private readonly ILogixBlockEngine _engine;
    private readonly Func<Func<Task>, Task<SessionOpenResult>> _openSession;
    private readonly Action<string> _log;
    private readonly ILadderWriter _writer;

    public LogixBlockTools(
        ILogixBlockEngine engine,
        Func<Func<Task>, Task<SessionOpenResult>> openSession,
        Action<string> log,
        ILadderWriter? writer = null)
    {
        _engine = engine;
        _openSession = openSession;
        _log = log;
        _writer = writer ?? new L5xLadderWriter();
    }

    public async Task<ImportBlockResult> ImportAsync(ImportBlockInput input)
    {
        var result = new ImportBlockResult { BlockName = input.Block.Name };
        var written = _writer.Write(input.Block);
        if (await Blocked(input.Platform, input.ProjectPath, result.Errors, written.Errors).ConfigureAwait(false))
        {
            return result;
        }
        var name = input.Block.Name;
        try
        {
            if (!input.Overwrite && Named(await Collection(AoisPath).ConfigureAwait(false), "AddOnInstructionDefinition", name) != null)
            {
                result.Errors.Add(BlockToolInputs.BlockError(Platform, name, Messages.BlockAlreadyExists(name)));
                return result;
            }
            var imported = await _engine.ImportAsync(AoisPath, written.Text!).ConfigureAwait(false);
            if (!imported.Ok)
            {
                result.Errors.Add(BlockToolInputs.BlockError(
                    Platform, name, Messages.BlockImportRejected(Platform, name), imported.OriginalMessage));
                return result;
            }
            await _engine.SaveAsync().ConfigureAwait(false);
            result.Imported = true;
            result.Created.Add("block:" + name);
        }
        catch (Exception error) when (error is not OutOfMemoryException)
        {
            result.Errors.Add(BlockToolInputs.BlockError(
                Platform, name, Messages.BlockImportRejected(Platform, name), BlockToolInputs.OneLine(error)));
        }
        _log($"[{Platform}] import_block: {name} {(result.Imported ? "imported" : "not imported")}, {result.Errors.Count} errors");
        return result;
    }

    /// <summary>
    /// <c>open_project_copy</c>: copies an existing project to the working folder and opens the
    /// copy. Studio 5000 is never given the original. When the copy cannot be opened it is removed
    /// and the engineer gets a manual instruction.
    /// </summary>
    public async Task<OpenProjectCopyResult> OpenCopyAsync(OpenProjectCopyInput input)
    {
        var result = new OpenProjectCopyResult();
        if (!string.Equals(input.Platform, Platform, StringComparison.Ordinal))
        {
            result.Errors.Add(ProjectErrors.Other(Platform, Messages.WrongPlatform(input.Platform, Platform)));
            return result;
        }
        var copy = ProjectCopier.Copy(Platform, input.SourcePath, input.WorkDir);
        if (copy.Error != null)
        {
            result.Errors.Add(copy.Error);
            return result;
        }
        try
        {
            var session = await _openSession(() => _engine.EnsureOpenAsync(copy.ProjectPath!)).ConfigureAwait(false);
            if (!session.Connected)
            {
                ProjectCopier.Discard(Platform, copy.ProjectPath!);
                result.Errors.Add(ProjectOpenFailures.Error(Platform, session.LastFailure, Messages.ProjectCopyNotOpened(Platform)));
                return result;
            }
            await AddBlocks(result.Blocks).ConfigureAwait(false);
            var local = (await Collection("Controller/Modules").ConfigureAwait(false)).Elements("Module")
                .FirstOrDefault(module => Same(Name(module), "Local"));
            result.Controller = (string?)local?.Attribute("CatalogNumber") ?? "";
            result.ProjectPath = copy.ProjectPath;
            result.Opened = true;
        }
        catch (Exception error) when (error is not OutOfMemoryException)
        {
            result.Blocks.Clear();
            ProjectCopier.Discard(Platform, copy.ProjectPath!);
            result.Errors.Add(ProjectOpenFailures.Error(Platform, BlockToolInputs.OneLine(error), Messages.ProjectCopyNotOpened(Platform)));
        }
        _log($"[{Platform}] open_project_copy: {(result.Opened ? "opened a copy" : "not opened")}, {result.Blocks.Count} blocks, {result.Errors.Count} errors");
        return result;
    }

    /// <summary>Programs, routines and AOIs of the open project.</summary>
    private async Task AddBlocks(List<BlockInfo> blocks)
    {
        foreach (var program in (await Collection(ProgramsPath).ConfigureAwait(false)).Elements("Program"))
        {
            blocks.Add(new BlockInfo { Name = Name(program), Kind = BlockKinds.Program, Language = "" });
            foreach (var routine in program.Elements("Routines").Elements("Routine"))
            {
                blocks.Add(new BlockInfo { Name = Name(routine), Kind = BlockKinds.Routine, Language = (string?)routine.Attribute("Type") ?? "" });
            }
        }
        foreach (var aoi in (await Collection(AoisPath).ConfigureAwait(false)).Elements("AddOnInstructionDefinition"))
        {
            var language = (string?)aoi.Elements("Routines").Elements("Routine").FirstOrDefault()?.Attribute("Type") ?? "";
            blocks.Add(new BlockInfo { Name = Name(aoi), Kind = BlockKinds.Aoi, Language = language });
        }
    }

    public async Task<ListBlocksResult> ListAsync(ListBlocksInput input)
    {
        var result = new ListBlocksResult();
        if (await Blocked(input.Platform, input.ProjectPath, result.Errors, null).ConfigureAwait(false))
        {
            return result;
        }
        try
        {
            await AddBlocks(result.Blocks).ConfigureAwait(false);
        }
        catch (Exception error) when (error is not OutOfMemoryException)
        {
            result.Errors.Add(ProjectOpenFailures.Error(Platform, BlockToolInputs.OneLine(error), Messages.StepFailed("listar los bloques")));
        }
        return result;
    }

    public async Task<AddBlockCallResult> AddCallAsync(AddBlockCallInput input)
    {
        var result = new AddBlockCallResult();
        if (await Blocked(input.Platform, input.ProjectPath, result.Errors, null).ConfigureAwait(false))
        {
            return result;
        }
        try
        {
            var aoi = Named(await Collection(AoisPath).ConfigureAwait(false), "AddOnInstructionDefinition", input.BlockName);
            if (aoi == null)
            {
                result.Errors.Add(BlockToolInputs.BlockError(Platform, input.BlockName, Messages.BlockNotFound(input.BlockName)));
                return result;
            }
            // Every required parameter is an operand of the call, in the order of the definition.
            var required = aoi.Elements("Parameters").Elements("Parameter")
                .Where(parameter => (string?)parameter.Attribute("Required") == "true").Select(Name).ToList();
            var unknown = input.Arguments.FirstOrDefault(argument => !required.Any(parameter => Same(parameter, argument.Parameter)));
            if (unknown != null)
            {
                result.Errors.Add(BlockToolInputs.BlockError(Platform, input.BlockName, Messages.CallUnknownParameter(unknown.Parameter, input.BlockName)));
                return result;
            }
            var operands = new List<string>();
            foreach (var parameter in required)
            {
                var argument = input.Arguments.FirstOrDefault(candidate => Same(candidate.Parameter, parameter));
                if (argument == null)
                {
                    result.Errors.Add(BlockToolInputs.BlockError(Platform, input.BlockName, Messages.CallMissingArgument(parameter, input.BlockName)));
                    return result;
                }
                operands.Add(argument.Operand.Trim());
            }

            var programs = await Collection(ProgramsPath).ConfigureAwait(false);
            var routine = programs.Elements("Program").Elements("Routines").Elements("Routine")
                .FirstOrDefault(candidate => Same(Name(candidate), input.TargetBlock));
            string program;
            int rungs;
            if (routine != null)
            {
                program = Name(routine.Parent!.Parent!);
                rungs = routine.Descendants("Rung").Count();
            }
            else if (!programs.Elements("Program").Any() && Same(input.TargetBlock, L5xCall.MainRoutine))
            {
                // Measured: a project the SDK creates has no task, program or routine.
                if (!await Create(TasksPath, L5xCall.TaskFile(L5xCall.MainTask, L5xCall.MainProgram), L5xCall.MainProgram, result, before: true).ConfigureAwait(false))
                {
                    return result;
                }
                program = L5xCall.MainProgram;
                rungs = 1;
            }
            else
            {
                result.Errors.Add(BlockToolInputs.BlockError(Platform, input.TargetBlock, Messages.CallTargetNotFound(input.TargetBlock)));
                return result;
            }

            if (Named(await Collection(TagsPath).ConfigureAwait(false), "Tag", input.InstanceName) == null)
            {
                var tag = await _engine.ImportAsync(TagsPath, L5xCall.InstanceTagFile(input.InstanceName, Name(aoi))).ConfigureAwait(false);
                if (!tag.Ok)
                {
                    result.Errors.Add(BlockToolInputs.BlockError(
                        Platform, input.InstanceName, Messages.InstanceNotCreated(Platform, input.InstanceName), tag.OriginalMessage));
                    return result;
                }
                result.Created.Add("instance:" + input.InstanceName);
            }

            var text = $"{Name(aoi)}({string.Join(",", new[] { input.InstanceName }.Concat(operands))});";
            var added = await _engine.ImportRungsAsync(
                L5xCall.RoutinePath(program, input.TargetBlock), (uint)rungs, 0, L5xCall.RungFile(program, input.TargetBlock, text)).ConfigureAwait(false);
            if (!added.Ok)
            {
                result.Errors.Add(BlockToolInputs.BlockError(
                    Platform, input.TargetBlock, Messages.CallNotAdded(Platform, input.TargetBlock), added.OriginalMessage));
                return result;
            }
            await _engine.SaveAsync().ConfigureAwait(false);
            result.Added = true;
            result.Network = rungs;
        }
        catch (Exception error) when (error is not OutOfMemoryException)
        {
            result.Errors.Add(BlockToolInputs.BlockError(
                Platform, input.TargetBlock, Messages.CallNotAdded(Platform, input.TargetBlock), BlockToolInputs.OneLine(error)));
        }
        _log(string.Create(
            CultureInfo.InvariantCulture,
            $"[{Platform}] add_block_call: {input.BlockName} in {input.TargetBlock} {(result.Added ? "added" : "not added")}, {result.Errors.Count} errors"));
        return result;
    }

    /// <summary>
    /// Creates MainProgram with MainRoutine and schedules it in a continuous task. The program is
    /// imported first: the task refers to it.
    /// </summary>
    private async Task<bool> Create(string tasksPath, string taskFile, string program, AddBlockCallResult result, bool before)
    {
        var created = await _engine.ImportAsync(ProgramsPath, L5xCall.ProgramFile(program, L5xCall.MainRoutine)).ConfigureAwait(false);
        if (created.Ok)
        {
            created = await _engine.ImportAsync(tasksPath, taskFile).ConfigureAwait(false);
        }
        if (!created.Ok)
        {
            result.Errors.Add(BlockToolInputs.BlockError(Platform, program, Messages.ProgramNotCreated(program), created.OriginalMessage));
            return false;
        }
        if (before)
        {
            result.Created.AddRange(["task:" + L5xCall.MainTask, "program:" + program, "routine:" + L5xCall.MainRoutine]);
        }
        return true;
    }

    /// <summary>The collection element (Programs, Tags…) of an export of the open project.</summary>
    private async Task<XElement> Collection(string xPath)
    {
        var name = xPath[(xPath.LastIndexOf('/') + 1)..];
        var document = XDocument.Parse(await _engine.ExportAsync(xPath).ConfigureAwait(false));
        // An export also carries context and dependencies; the collection asked for is the target.
        var found = document.Descendants(name).FirstOrDefault(element => (string?)element.Attribute("Use") == "Target")
            ?? document.Descendants(name).FirstOrDefault();
        return found ?? new XElement(name);
    }

    private static XElement? Named(XElement collection, string element, string name) =>
        collection.Elements(element).FirstOrDefault(candidate => Same(Name(candidate), name));

    private static string Name(XElement element) => (string?)element.Attribute("Name") ?? "";

    private static bool Same(string left, string right) => string.Equals(left, right, StringComparison.OrdinalIgnoreCase);

    /// <summary>Adds the errors that stop a call before it touches Studio 5000; true when there are any.</summary>
    private async Task<bool> Blocked(string platform, string projectPath, List<PlcError> errors, List<PlcError>? translation)
    {
        var wrong = BlockToolInputs.Check(Platform, platform, projectPath);
        if (wrong != null)
        {
            errors.Add(wrong);
            return true;
        }
        if (translation is { Count: > 0 })
        {
            errors.AddRange(translation);
            return true;
        }
        var session = await _openSession(() => _engine.EnsureOpenAsync(projectPath)).ConfigureAwait(false);
        if (!session.Connected)
        {
            errors.Add(ProjectOpenFailures.Error(Platform, session.LastFailure, session.Message));
            return true;
        }
        return false;
    }
}

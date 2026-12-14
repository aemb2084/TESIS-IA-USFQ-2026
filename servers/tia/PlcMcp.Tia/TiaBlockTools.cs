using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using System.Xml.Linq;
using PlcMcp.Common;
using PlcMcp.Common.Contract;
using PlcMcp.Common.Errors;
using PlcMcp.Common.Ladder;
using PlcMcp.Common.Projects;
using PlcMcp.Common.Session;

namespace PlcMcp.Tia
{
    /// <summary>One parameter of a function block, as its SimaticML interface declares it.</summary>
    public sealed class CallParameter
    {
        public CallParameter(string name, string section, string type)
        {
            Name = name;
            Section = section;
            Type = type;
        }

        public string Name { get; }

        /// <summary>Input, Output or InOut.</summary>
        public string Section { get; }

        public string Type { get; }
    }

    /// <summary>
    /// The network that calls a function block. Openness has no call to add a network
    /// (TESIS-TASK-C5-FACTIBILIDAD): the target block is exported, one compile unit is appended to
    /// its XML and the block is imported again. Nothing else of the XML is touched.
    /// </summary>
    public static class SimaticMlCall
    {
        private static readonly XNamespace Itf = "http://www.siemens.com/automation/Openness/SW/Interface/v5";
        private static readonly XNamespace Flg = "http://www.siemens.com/automation/Openness/SW/NetworkSource/FlgNet/v5";

        /// <summary>The parameters of an exported function block, in interface order.</summary>
        public static IReadOnlyList<CallParameter> ReadInterface(XDocument block)
        {
            var parameters = new List<CallParameter>();
            foreach (var section in block.Descendants(Itf + "Section"))
            {
                var name = (string)section.Attribute("Name");
                // Only the direct sections of the block: the members of a timer have their own.
                if ((name == "Input" || name == "Output" || name == "InOut") && section.Parent?.Parent?.Name.LocalName == "Interface")
                {
                    parameters.AddRange(section.Elements(Itf + "Member").Select(member =>
                        new CallParameter((string)member.Attribute("Name"), name, (string)member.Attribute("Datatype"))));
                }
            }
            return parameters;
        }

        /// <summary>
        /// Appends the network with the call after the last network of <paramref name="target"/>
        /// and returns its 1-based number. Arguments are global tags, or literals (numbers, true, false).
        /// </summary>
        public static int Append(
            XDocument target,
            string blockName,
            string instanceName,
            IReadOnlyList<CallParameter> parameters,
            IReadOnlyList<BlockArgument> arguments)
        {
            var uid = 21;
            var accesses = new List<XElement>();
            var wires = new List<Func<int, XElement>>();
            var callInfo = new XElement(
                Flg + "CallInfo",
                new XAttribute("Name", blockName),
                new XAttribute("BlockType", "FB"));
            foreach (var parameter in parameters)
            {
                callInfo.Add(new XElement(
                    Flg + "Parameter",
                    new XAttribute("Name", parameter.Name),
                    new XAttribute("Section", parameter.Section),
                    new XAttribute("Type", parameter.Type)));
                var argument = arguments.FirstOrDefault(candidate => string.Equals(candidate.Parameter, parameter.Name, StringComparison.OrdinalIgnoreCase));
                if (argument == null)
                {
                    // A parameter of an FB may stay unconnected, but TIA Portal rejects a declared
                    // parameter without a wire: it gets an explicit open end (measured).
                    var openPin = parameter.Name;
                    var openOutput = parameter.Section == "Output";
                    wires.Add(call => openOutput
                        ? new XElement(Flg + "Wire", NameCon(call, openPin), new XElement(Flg + "OpenCon"))
                        : new XElement(Flg + "Wire", new XElement(Flg + "OpenCon"), NameCon(call, openPin)));
                    continue;
                }
                var access = Access(argument.Operand, parameter.Type);
                access.SetAttributeValue("UId", uid++);
                // Scope first, as TIA Portal writes it.
                var scope = access.Attribute("Scope")!;
                scope.Remove();
                access.ReplaceAttributes(scope, access.Attributes().ToList());
                accesses.Add(access);
                var accessId = (string)access.Attribute("UId");
                var pin = parameter.Name;
                var output = parameter.Section == "Output";
                wires.Add(call => output
                    ? new XElement(Flg + "Wire", NameCon(call, pin), new XElement(Flg + "IdentCon", new XAttribute("UId", accessId)))
                    : new XElement(Flg + "Wire", new XElement(Flg + "IdentCon", new XAttribute("UId", accessId)), NameCon(call, pin)));
            }

            var callId = uid++;
            var instanceId = uid++;
            callInfo.AddFirst(new XElement(
                Flg + "Instance",
                new XAttribute("Scope", "GlobalVariable"),
                new XAttribute("UId", instanceId),
                new XElement(Flg + "Component", new XAttribute("Name", instanceName))));
            var wiresElement = new XElement(
                Flg + "Wires",
                new XElement(Flg + "Wire", new XElement(Flg + "Powerrail"), NameCon(callId, "en")));
            wiresElement.Add(wires.Select(wire => wire(callId)));
            foreach (var open in wiresElement.Descendants(Flg + "OpenCon"))
            {
                open.SetAttributeValue("UId", uid++);
            }
            foreach (var wire in wiresElement.Elements())
            {
                wire.SetAttributeValue("UId", uid++);
            }

            var owner = target.Root!.Elements().First(element => element.Name.LocalName.StartsWith("SW.Blocks.", StringComparison.Ordinal));
            var objects = owner.Element("ObjectList") ?? throw new InvalidDataException("The block has no ObjectList.");
            var next = target.Descendants().Attributes("ID")
                .Select(id => int.Parse((string)id, NumberStyles.HexNumber, CultureInfo.InvariantCulture)).DefaultIfEmpty(0).Max() + 1;
            var unit = new XElement(
                "SW.Blocks.CompileUnit",
                new XAttribute("ID", next.ToString("X", CultureInfo.InvariantCulture)),
                new XAttribute("CompositionName", "CompileUnits"),
                new XElement(
                    "AttributeList",
                    new XElement(
                        "NetworkSource",
                        new XElement(
                            Flg + "FlgNet",
                            new XElement(Flg + "Parts", accesses, new XElement(Flg + "Call", new XAttribute("UId", callId), callInfo)),
                            wiresElement)),
                    new XElement("ProgrammingLanguage", "LAD")));
            var units = objects.Elements("SW.Blocks.CompileUnit").ToList();
            if (units.Count > 0)
            {
                units[units.Count - 1].AddAfterSelf(unit);
            }
            else
            {
                objects.Add(unit);
            }
            return units.Count + 1;
        }

        private static XElement NameCon(int callId, string pin) =>
            new XElement(Flg + "NameCon", new XAttribute("UId", callId), new XAttribute("Name", pin));

        /// <summary>
        /// A global tag, or a literal written as TIA Portal expects it for the type of the
        /// parameter (measured: "The value '0' cannot be set for the parameter of the type 'Real'").
        /// </summary>
        private static XElement Access(string operand, string type)
        {
            var text = operand.Trim();
            var boolean = string.Equals(text, "true", StringComparison.OrdinalIgnoreCase) || string.Equals(text, "false", StringComparison.OrdinalIgnoreCase);
            var number = double.TryParse(text, NumberStyles.AllowLeadingSign | NumberStyles.AllowDecimalPoint, CultureInfo.InvariantCulture, out var value);
            if (!boolean && !number)
            {
                return new XElement(
                    Flg + "Access",
                    new XAttribute("Scope", "GlobalVariable"),
                    new XElement(Flg + "Symbol", new XElement(Flg + "Component", new XAttribute("Name", text))));
            }
            if (type == "Time")
            {
                return new XElement(
                    Flg + "Access",
                    new XAttribute("Scope", "TypedConstant"),
                    new XElement(Flg + "Constant", new XElement(Flg + "ConstantValue", "T#" + text + "MS")));
            }
            string literal;
            if (type == "Bool")
            {
                literal = boolean ? text.ToUpperInvariant() : (value != 0 ? "TRUE" : "FALSE");
            }
            else if (type == "Real" || type == "LReal")
            {
                literal = text.IndexOf('.') >= 0 ? text : text + ".0";
            }
            else
            {
                literal = text;
            }
            return new XElement(
                Flg + "Access",
                new XAttribute("Scope", "LiteralConstant"),
                new XElement(Flg + "Constant", new XElement(Flg + "ConstantType", type), new XElement(Flg + "ConstantValue", literal)));
        }
    }

    /// <summary>
    /// <c>import_block</c>, <c>list_blocks</c> and <c>add_block_call</c> of mcp-tia. The block is
    /// translated by code (<see cref="SimaticMlWriter"/>); what TIA Portal rejects comes back in
    /// the common error format with the manufacturer's text.
    /// </summary>
    public sealed class TiaBlockTools
    {
        private const string Platform = Platforms.Tia;

        private readonly ITiaBlockEngine _engine;
        private readonly ITiaCompilerEngine _compiler;
        private readonly Func<Task<SessionOpenResult>> _openSession;
        private readonly Action<string> _log;
        private readonly ILadderWriter _writer;

        public TiaBlockTools(
            ITiaBlockEngine engine,
            ITiaCompilerEngine compiler,
            Func<Task<SessionOpenResult>> openSession,
            Action<string> log,
            ILadderWriter? writer = null)
        {
            _engine = engine;
            _compiler = compiler;
            _openSession = openSession;
            _log = log;
            _writer = writer ?? new SimaticMlWriter();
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
            var file = TempFile();
            try
            {
                if (!input.Overwrite && Exists(input.ProjectPath, name))
                {
                    result.Errors.Add(BlockToolInputs.BlockError(Platform, name, Messages.BlockAlreadyExists(name)));
                    return result;
                }
                File.WriteAllText(file, written.Text);
                _engine.ImportBlock(input.ProjectPath, file);
                _engine.Save(input.ProjectPath);
                result.Imported = true;
                result.Created.Add("block:" + name);
            }
            catch (Exception error)
            {
                result.Errors.Add(BlockToolInputs.BlockError(
                    Platform, name, Messages.BlockImportRejected(Platform, name), BlockToolInputs.OneLine(error)));
            }
            finally
            {
                File.Delete(file);
            }
            _log($"[{Platform}] import_block: {name} {(result.Imported ? "imported" : "not imported")}, {result.Errors.Count} errors");
            return result;
        }

        /// <summary>
        /// <c>open_project_copy</c>: copies an existing project to the working folder and opens
        /// the copy. TIA Portal is never given the original. When the copy cannot be opened it is
        /// removed and the engineer gets a manual instruction.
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
            var session = await _openSession().ConfigureAwait(false);
            if (!session.Connected)
            {
                ProjectCopier.Discard(Platform, copy.ProjectPath!);
                result.Errors.Add(ProjectOpenFailures.Error(Platform, session.LastFailure, session.Message));
                return result;
            }
            try
            {
                foreach (var block in _engine.ListBlocks(copy.ProjectPath!))
                {
                    result.Blocks.Add(new BlockInfo { Name = block.Name, Kind = Kind(block.Kind), Language = block.Language });
                }
                result.Controller = _engine.ControllerName(copy.ProjectPath!);
                result.ProjectPath = copy.ProjectPath;
                result.Opened = true;
            }
            catch (Exception error)
            {
                result.Blocks.Clear();
                ProjectCopier.Discard(Platform, copy.ProjectPath!);
                result.Errors.Add(ProjectOpenFailures.Error(Platform, BlockToolInputs.OneLine(error), Messages.ProjectCopyNotOpened(Platform)));
            }
            _log($"[{Platform}] open_project_copy: {(result.Opened ? "opened a copy" : "not opened")}, {result.Blocks.Count} blocks, {result.Errors.Count} errors");
            return result;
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
                foreach (var block in _engine.ListBlocks(input.ProjectPath))
                {
                    result.Blocks.Add(new BlockInfo { Name = block.Name, Kind = Kind(block.Kind), Language = block.Language });
                }
            }
            catch (Exception error)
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
            var targetFile = TempFile();
            var blockFile = TempFile();
            try
            {
                var blocks = _engine.ListBlocks(input.ProjectPath);
                if (!blocks.Any(block => Same(block.Name, input.BlockName) && block.Kind == "FB"))
                {
                    result.Errors.Add(BlockToolInputs.BlockError(Platform, input.BlockName, Messages.BlockNotFound(input.BlockName)));
                    return result;
                }
                if (!blocks.Any(block => Same(block.Name, input.TargetBlock) && Kind(block.Kind) != BlockKinds.DataBlock))
                {
                    result.Errors.Add(BlockToolInputs.BlockError(Platform, input.TargetBlock, Messages.CallTargetNotFound(input.TargetBlock)));
                    return result;
                }

                // Openness only exports compiled blocks, so the program is compiled first; its
                // errors are the answer when it does not compile.
                foreach (var message in _compiler.Compile(input.ProjectPath))
                {
                    if (message.Severity == TiaCompilerMessage.Error && message.Parents.Contains("Program blocks"))
                    {
                        result.Errors.Add(TiaMessageTranslator.Translate(message.Description, message.Path, message.Parents));
                    }
                }
                if (result.Errors.Count > 0)
                {
                    return result;
                }

                _engine.ExportBlock(input.ProjectPath, input.BlockName, blockFile);
                var parameters = SimaticMlCall.ReadInterface(XDocument.Load(blockFile));
                var unknown = input.Arguments.FirstOrDefault(argument => !parameters.Any(parameter => Same(parameter.Name, argument.Parameter)));
                if (unknown != null)
                {
                    result.Errors.Add(BlockToolInputs.BlockError(
                        Platform, input.BlockName, Messages.CallUnknownParameter(unknown.Parameter, input.BlockName)));
                    return result;
                }

                _engine.ExportBlock(input.ProjectPath, input.TargetBlock, targetFile);
                var target = XDocument.Load(targetFile);
                var network = SimaticMlCall.Append(target, input.BlockName, input.InstanceName, parameters, input.Arguments);
                if (!blocks.Any(block => Same(block.Name, input.InstanceName)))
                {
                    _engine.CreateInstanceDb(input.ProjectPath, input.BlockName, input.InstanceName);
                    result.Created.Add("instance:" + input.InstanceName);
                }
                target.Save(targetFile);
                _engine.ImportBlock(input.ProjectPath, targetFile);
                _engine.Save(input.ProjectPath);
                result.Added = true;
                result.Network = network;
            }
            catch (Exception error)
            {
                result.Errors.Add(BlockToolInputs.BlockError(
                    Platform, input.TargetBlock, Messages.CallNotAdded(Platform, input.TargetBlock), BlockToolInputs.OneLine(error)));
            }
            finally
            {
                File.Delete(targetFile);
                File.Delete(blockFile);
            }
            _log($"[{Platform}] add_block_call: {input.BlockName} in {input.TargetBlock} {(result.Added ? "added" : "not added")}, {result.Errors.Count} errors");
            return result;
        }

        /// <summary>The kind of the contract for a block type of Openness.</summary>
        public static string Kind(string opennessType)
        {
            switch (opennessType)
            {
                case "OB":
                    return BlockKinds.Program;
                case "FB":
                    return BlockKinds.FunctionBlock;
                case "FC":
                    return BlockKinds.Function;
                default:
                    return BlockKinds.DataBlock;
            }
        }

        /// <summary>Adds the errors that stop a call before it touches TIA Portal; true when there are any.</summary>
        private async Task<bool> Blocked(string platform, string projectPath, List<PlcError> errors, List<PlcError>? translation)
        {
            var wrong = BlockToolInputs.Check(Platform, platform, projectPath);
            if (wrong != null)
            {
                errors.Add(wrong);
                return true;
            }
            if (translation != null && translation.Count > 0)
            {
                errors.AddRange(translation);
                return true;
            }
            var session = await _openSession().ConfigureAwait(false);
            if (!session.Connected)
            {
                errors.Add(ProjectOpenFailures.Error(Platform, session.LastFailure, session.Message));
                return true;
            }
            return false;
        }

        private bool Exists(string projectPath, string name) =>
            _engine.ListBlocks(projectPath).Any(block => Same(block.Name, name));

        private static bool Same(string left, string right) => string.Equals(left, right, StringComparison.OrdinalIgnoreCase);

        // A name that does not exist yet: Openness refuses to export over a file.
        private static string TempFile() => Path.Combine(Path.GetTempPath(), "mcp-tia-" + Guid.NewGuid().ToString("N") + ".xml");
    }
}
